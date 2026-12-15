from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from utils.cache.artefact_urls import ARGOS_NET, HUB_RESOLVE, path_segments
from utils.update.level import bump_level
from utils.update.models.bump import (
    MAJOR,
    PATCH,
    Answer,
    Bump,
    bumped,
    day,
    highest,
    numbers,
    pin_of,
    same_major,
    semver_of,
)
from utils.update.models.registry import SHA256_PREFIX

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from utils.cache.artefacts import Artefact
    from utils.models.schema import Model

    Fetch = Callable[..., bytes]

HUB_API = "https://huggingface.co/api/models/{repo}/revision/main?blobs=true"
GITHUB_RELEASES = "https://api.github.com/repos/{repo}/releases?per_page=100"
GITHUB_DOWNLOAD = "/releases/download/"
ARGOS_INDEX = (
    "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
)
ARGOS_PACKAGE = re.compile(r"(.+)-([0-9]+_[0-9]+(?:_[0-9]+)?)\.argosmodel")


def _digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _hub_path(url: str) -> tuple[str, str]:
    segments = path_segments(urlsplit(url).path)
    at = segments.index(HUB_RESOLVE)
    return segments[at + 1], "/".join(segments[at + 2 :])


def _hub_file(artefact: Artefact, commit: str, sibling: dict, get: Fetch) -> dict:
    revision, _ = _hub_path(artefact.url)
    url = artefact.url.replace(
        f"/{HUB_RESOLVE}/{revision}/", f"/{HUB_RESOLVE}/{commit}/"
    )
    lfs = sibling.get("lfs")
    if isinstance(lfs, dict) and lfs.get("sha256"):
        digest, size = str(lfs["sha256"]), int(lfs.get("size") or sibling["size"])
    else:
        body = get(url)
        digest, size = _digest(body), len(body)
    return {"url": url, "revision": commit, "sha256": digest, "bytes": str(size)}


def huggingface(model: Model, files: list[Artefact], get: Fetch) -> Answer:
    """
    Args:
        model: a Hugging Face model the updater watches.
        files: the artefacts bound to it.
        get: reads an https URL.

    Returns:
        A patch bump moving ``revision``, the url ref, ``sha256`` and
        ``bytes`` of every bound file to the commit at ``main``, when that
        commit changes a pinned file; a report, and no bump, when a pinned
        file is missing at ``main``.
    """
    pin = pin_of(model, files)
    info = json.loads(get(HUB_API.format(repo=model.repo)))
    commit = str(info["sha"])
    if all(item.revision == commit for item in files):
        return Answer(pin)
    siblings = {
        str(entry.get("rfilename")): entry
        for entry in info.get("siblings", [])
        if isinstance(entry, dict)
    }
    paths = {item.name: _hub_path(item.url)[1] for item in files}
    missing = sorted(path for path in paths.values() if path not in siblings)
    if missing:
        line = (
            f"{model.role}/{model.key}: {', '.join(missing)} missing at main of "
            f"{model.repo}; not bumped"
        )
        return Answer(pin, reports=(line,))
    moved = {
        item.name: _hub_file(item, commit, siblings[paths[item.name]], get)
        for item in files
    }
    if all(moved[item.name]["sha256"] == item.sha256 for item in files):
        return Answer(pin)
    manifest = {"version": bumped(model.version, PATCH)}
    bump = Bump(
        model.role, model.key, PATCH, manifest, moved, f"{model.repo} -> {commit}"
    )
    return Answer(pin, newer=commit, since=day(info.get("lastModified")), bumps=(bump,))


def _asset(artefact: Artefact, tag: str, release: dict, get: Fetch) -> dict | None:
    name = artefact.url.rsplit("/", 1)[1]
    asset = next(
        (
            entry
            for entry in release.get("assets", [])
            if isinstance(entry, dict) and entry.get("name") == name
        ),
        None,
    )
    if asset is None:
        return None
    url = artefact.url.replace(
        f"{GITHUB_DOWNLOAD}{artefact.revision}/", f"{GITHUB_DOWNLOAD}{tag}/"
    )
    digest, size = str(asset.get("digest") or ""), str(asset.get("size") or "")
    if not digest.startswith(SHA256_PREFIX):
        body = get(url)
        digest, size = SHA256_PREFIX + _digest(body), str(len(body))
    sha256 = digest.removeprefix(SHA256_PREFIX)
    return {"url": url, "revision": tag, "sha256": sha256, "bytes": size}


def _release_bump(
    model: Model, files: list[Artefact], release: dict, level: str, get: Fetch
) -> Bump | str:
    tag = str(release["tag_name"])
    moved = {}
    for item in files:
        found = _asset(item, tag, release, get)
        if found is None:
            return (
                f"{model.role}/{model.key}: release {tag} of {model.repo} has no "
                f"asset for {item.name}; not bumped"
            )
        moved[item.name] = found
    manifest = {"version": semver_of(tag)}
    return Bump(model.role, model.key, level, manifest, moved, f"{model.repo} -> {tag}")


def github_release(model: Model, files: list[Artefact], get: Fetch) -> Answer:
    """
    Args:
        model: a GitHub release model the updater watches.
        files: the artefacts bound to it, all assets of one release.
        get: reads an https URL.

    Returns:
        The newest stable release of the same generation as an ordinary bump
        and the newest of a later generation as a separate major bump; each
        moves url, revision, sha256 and bytes of every bound asset, or is
        reported instead when the release lacks one.
    """
    pin = pin_of(model, files)
    current = max((item.revision for item in files), key=numbers)
    releases = sorted(
        (
            entry
            for entry in json.loads(get(GITHUB_RELEASES.format(repo=model.repo)))
            if isinstance(entry, dict)
            and not entry.get("draft")
            and not entry.get("prerelease")
            and numbers(str(entry.get("tag_name") or "")) > numbers(current)
        ),
        key=lambda entry: numbers(str(entry["tag_name"])),
    )
    if not releases:
        return Answer(pin)
    same = [entry for entry in releases if same_major(current, entry["tag_name"])]
    chosen = [(same[-1], bump_level(current, same[-1]["tag_name"]))] if same else []
    if releases[-1] not in same:
        chosen.append((releases[-1], MAJOR))
    made = [_release_bump(model, files, entry, level, get) for entry, level in chosen]
    return Answer(
        pin,
        newer=str(releases[-1]["tag_name"]),
        since=day(releases[0].get("published_at")),
        bumps=tuple(item for item in made if isinstance(item, Bump)),
        reports=tuple(item for item in made if isinstance(item, str)),
    )


def argos_links(index: object) -> dict[str, tuple[str, str]]:
    """
    Args:
        index: the argospm index, a list of packages.

    Returns:
        Package stem (``translate-<from>_<to>``) to the revision and
        ``argos-net.com`` url of its newest listed package.
    """
    found: dict[str, tuple[str, str]] = {}
    for package in index if isinstance(index, list) else []:
        links = package.get("links", []) if isinstance(package, dict) else []
        for link in links:
            parts = urlsplit(str(link))
            segments = path_segments(parts.path)
            match = (
                ARGOS_PACKAGE.fullmatch(segments[-1])
                if parts.hostname == ARGOS_NET and segments
                else None
            )
            known = found.get(match[1], ("", ""))[0] if match else ""
            if match and numbers(match[2]) > numbers(known):
                found[match[1]] = (match[2], str(link))
    return found


def _argos_file(revision: str, url: str, get: Fetch) -> dict:
    body = get(url)
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        unpacked = sum(info.file_size for info in archive.infolist())
    return {
        "url": url,
        "revision": revision,
        "sha256": _digest(body),
        "bytes": str(len(body)),
        "unpacked_bytes": str(unpacked),
    }


def _argos_bump(model: Model, steps: dict, get: Fetch) -> Bump:
    level = highest(level for level, _ in steps.values())
    moved = {name: _argos_file(*newer, get) for name, (_, newer) in steps.items()}
    manifest = {"version": bumped(model.version, level)}
    note = f"{len(moved)} Argos packages: " + ", ".join(sorted(moved))
    return Bump(model.role, model.key, level, manifest, moved, note)


def argos(model: Model, files: Iterable[Artefact], index: object, get: Fetch) -> Answer:
    """
    Args:
        model: the Argos model the updater watches.
        files: the Argos packages bound to it.
        index: the argospm index.
        get: reads an https URL.

    Returns:
        One bump of every package the index lists newer, rewriting url,
        revision, sha256, bytes and unpacked bytes; packages whose step is a
        major go into a separate major bump.
    """
    listed = list(files)
    links = argos_links(index)
    steps = {}
    for item in listed:
        match = ARGOS_PACKAGE.fullmatch(item.url.rsplit("/", 1)[1])
        newer = links.get(match[1]) if match else None
        if newer and numbers(newer[0]) > numbers(item.revision):
            steps[item.name] = (bump_level(item.revision, newer[0]), newer)
    groups = [
        {name: step for name, step in steps.items() if (step[0] == MAJOR) is breaking}
        for breaking in (False, True)
    ]
    return Answer(
        pin_of(model, listed),
        newer=",".join(sorted(f"{n}@{step[1][0]}" for n, step in steps.items())),
        bumps=tuple(_argos_bump(model, group, get) for group in groups if group),
    )
