"""Every addon pinned to a release still resolves upstream.

An addon may carry ``config.archive``: the deploy fetches that archive and
unpacks it instead of letting the app store pick the newest release. The pin
exists because a store can advertise a release whose artifact was never
published, and a deploy has no way to fall back from that.

The pin is worth exactly as long as the artifact outlives it. When upstream
retires the release, every deploy of that role fails at install time with a 404
and nothing in the failure names the declaration as the cause. The same shape
already cost this repository a red CI job on two runs, in the opposite
direction: the store offered a version whose archive answered 404.

An addon of the ``nextcloud-appstore`` catalog pins a ``version`` instead: the
deploy fetches that release from the store, or the newest one of its major once
the store has dropped it, so the store must list one of the two for the Nextcloud
major the role pins and serve its archive.

The declaration's shape is a repository fact and is asserted. Whether the
archive is still served is a network fact, so a timeout, a refused connection,
a rate limit or a server error is reported as unverified rather than failing, the way the sibling external
checks do: a firewalled runner must not turn a good pin red. An answer that
contradicts the pin is a defect in the repository and does fail.
"""

from __future__ import annotations

import concurrent.futures
import http.client
import json
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import requests

from utils.annotations.message import warning
from utils.cache.yaml import load_yaml_any
from utils.update.base import version_key
from utils.update.catalog import NEXTCLOUD_APPS_URL, nextcloud_app_releases
from utils.update.fetch import document
from utils.update.source import addon_entries, application_major

from . import PROJECT_ROOT

_ADDON_GLOB = "*/meta/addons/*.yml"
_USER_AGENT = "infinito-nexus-addon-pin-check"
_TIMEOUT_SECONDS = 20
_MAX_WORKERS = 4


def _pinned_archives() -> list[tuple[str, str, str]]:
    """Every ``(role, addon, archive)`` an addon pins, in path order."""
    found: list[tuple[str, str, str]] = []
    for addon_file in sorted((PROJECT_ROOT / "roles").glob(_ADDON_GLOB)):
        spec = load_yaml_any(str(addon_file), default_if_missing={}) or {}
        archive = (spec.get("config") or {}).get("archive")
        if not archive:
            continue
        role = addon_file.parent.parent.parent.name
        found.append((role, addon_file.stem, str(archive)))
    return found


def _relative(role: str, addon: str) -> str:
    return str(Path("roles") / role / "meta" / "addons" / f"{addon}.yml")


def _reachable(url: str) -> tuple[str, str]:
    """Return (kind, detail); a redirect to a release CDN counts as reachable."""
    try:
        response = requests.get(
            url,
            allow_redirects=True,
            headers={"User-Agent": _USER_AGENT, "Range": "bytes=0-0"},
            stream=True,
            timeout=_TIMEOUT_SECONDS,
        )
        try:
            status = response.status_code
        finally:
            response.close()
    except requests.Timeout as exc:
        return "unverified", f"Timeout: {exc}"
    except requests.RequestException as exc:
        return "unverified", f"{type(exc).__name__}: {exc}"

    if status < 400:
        return "ok", f"HTTP {status}"
    if status == 429 or status >= 500:
        return "unverified", f"HTTP {status}"
    return "gone", f"HTTP {status}"


def _store_answer(body: str, app_id: str, major: int, version: str) -> tuple[str, str]:
    """Return (kind, detail) of one app store pin.

    Args:
        body: the store's app list.
        app_id: the app's id in the store.
        major: Nextcloud major the role pins.
        version: the pinned release.
    """
    try:
        releases = nextcloud_app_releases(body, app_id, major)
    except (KeyError, ValueError, TypeError) as exc:
        return "unverified", f"no app list: {type(exc).__name__}: {exc}"
    except LookupError as exc:
        return "gone", str(exc)
    if version in releases:
        return _reachable(releases[version])
    app = next(app for app in json.loads(body) if app["id"] == app_id)
    if any(
        release["version"] == version and not release["isNightly"]
        for release in app["releases"]
    ):
        return "gone", f"release {version} does not support Nextcloud {major}"
    successors = [
        release
        for release in releases
        if version_key(release)[0] == version_key(version)[0]
        and version_key(release) > version_key(version)
    ]
    if not successors:
        return "gone", f"the store lists no release {version} for Nextcloud {major}"
    return _reachable(releases[max(successors, key=version_key)])


class TestPinnedAddonArchivesAvailable(unittest.TestCase):
    def test_every_pinned_archive_is_an_absolute_url(self) -> None:
        malformed = [
            f"{role}.{addon}: {archive!r} is not an absolute URL"
            for role, addon, archive in _pinned_archives()
            if not urlsplit(archive).scheme or not urlsplit(archive).netloc
        ]
        self.assertFalse(
            malformed,
            f"{len(malformed)} addon pin(s) cannot be fetched. 'config.archive' "
            "must be an absolute URL to a release artifact:\n"
            + "\n".join(f"  {line}" for line in malformed),
        )

    def test_every_pinned_archive_is_still_served(self) -> None:
        pins = _pinned_archives()
        if not pins:
            self.skipTest("no addon pins a release archive")

        with concurrent.futures.ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
            answers = list(pool.map(_reachable, [archive for _, _, archive in pins]))

        retired = []
        for (role, addon, archive), (kind, detail) in zip(pins, answers, strict=True):
            if kind == "ok":
                continue
            if kind == "unverified":
                warning(
                    f"{role}.{addon}: {archive} was not checked ({detail})",
                    title="Addon pin unverified",
                    file=_relative(role, addon),
                )
                continue
            retired.append(f"{role}.{addon}: {archive} answered {detail}")

        self.assertFalse(
            retired,
            f"{len(retired)} pinned addon archive(s) are gone upstream. Every "
            "deploy of the role fails at install time until the pin moves to a "
            "release that is still published:\n"
            + "\n".join(f"  {line}" for line in retired),
        )

    def test_every_app_store_pin_is_still_offered(self) -> None:
        pins = [
            entry
            for entry in addon_entries(PROJECT_ROOT)
            if entry.source["type"] == "nextcloud_app"
        ]
        try:
            body = document(NEXTCLOUD_APPS_URL)
        except (OSError, http.client.HTTPException) as exc:
            warning(
                f"{len(pins)} app store pin(s) were not checked ({exc})",
                title="Addon pin unverified",
            )
            return

        gone = []
        for entry in pins:
            kind, detail = _store_answer(
                body,
                entry.source["upstream_id"],
                application_major(PROJECT_ROOT, entry.role),
                entry.current,
            )
            print(f"{entry.role}/addons/{entry.entity} {entry.current}: {detail}")
            if kind == "unverified":
                warning(
                    f"{entry.role}.{entry.entity}: {entry.current} was not checked "
                    f"({detail})",
                    title="Addon pin unverified",
                    file=_relative(entry.role, entry.entity),
                )
            elif kind == "gone":
                gone.append(f"{entry.role}.{entry.entity}: {detail}")

        self.assertFalse(
            gone,
            f"{len(gone)} addon pin(s) name a release the Nextcloud app store does "
            "not offer for the server, so a deploy without that app fails at install time:\n"
            + "\n".join(f"  {line}" for line in gone),
        )
