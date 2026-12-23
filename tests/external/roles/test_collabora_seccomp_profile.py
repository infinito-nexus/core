"""The pinned digest is the one of the seccomp profile Collabora ships.

web-svc-collabora downloads the profile at the tag of the pinned image and
stops when its digest differs from ``seccomp_sha256``. A new image version may
bring another profile, and every deploy then fails until the digest follows.

The check is external because the profile lives in the vendor's repository: it
fetches one file from raw.githubusercontent.com. A refused connection, a
timeout, a rate limit or a server error skips it as unverified; any other
status than 200 fails it.
"""

from __future__ import annotations

import hashlib
import json
import unittest

import requests

from utils.annotations.message import warning
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

_ROLE = PROJECT_ROOT / "roles/web-svc-collabora"
_SERVICES = _ROLE / ROLE_FILE_META_SERVICES
_TAG = "{{ COLLABORA_SECCOMP_TAG }}"
_JAIL_SYSCALLS = {"unshare", "mount", "umount2", "setns", "clone", "chroot"}
_TIMEOUT_SECONDS = 30


def permitted(profile: dict) -> set[str]:
    """
    Args:
        profile: a seccomp profile in Docker's format.

    Returns:
        The syscalls it permits to a container without a capability, on every
        architecture and whatever their arguments.
    """
    return {
        name
        for rule in profile["syscalls"]
        for name in rule["names"]
        if rule["action"] == "SCMP_ACT_ALLOW"
        and not rule.get("args")
        and not rule.get("includes")
    }


def _profile_url(image_version: str) -> str:
    year, month, minor, patch, _revision = image_version.split(".")
    url = load_yaml_any(str(_ROLE / ROLE_FILE_VARS_MAIN))["COLLABORA_SECCOMP_URL"]
    if url.count(_TAG) != 1:
        raise AssertionError(f"{url} does not name {_TAG} exactly once")
    return url.replace(_TAG, f"cp-{year}.{month}.{minor}-{patch}")


class TestCollaboraSeccompProfile(unittest.TestCase):
    def test_a_rule_bound_to_a_capability_does_not_count_as_permitted(self) -> None:
        allow = {"action": "SCMP_ACT_ALLOW"}
        profile = {
            "syscalls": [
                {**allow, "names": ["mount"], "includes": {"caps": ["CAP_SYS_ADMIN"]}},
                {**allow, "names": ["clone"], "args": [{"index": 0}]},
                {**allow, "names": ["chroot"]},
                {"action": "SCMP_ACT_ERRNO", "names": ["setns"]},
            ]
        }
        self.assertEqual(permitted(profile), {"chroot"})

    def test_the_pinned_profile_opens_the_document_jail(self) -> None:
        collabora = load_yaml_any(str(_SERVICES))["collabora"]
        url = _profile_url(collabora["version"])
        try:
            response = requests.get(url, timeout=_TIMEOUT_SECONDS)
        except requests.RequestException as exc:
            self._unverified(url, f"{type(exc).__name__}: {exc}")
        if response.status_code == 429 or response.status_code >= 500:
            self._unverified(url, f"HTTP {response.status_code}")
        self.assertEqual(
            response.status_code,
            200,
            f"{url} answered HTTP {response.status_code}; the release of the "
            "pinned image ships no profile at this path",
        )
        self.assertEqual(
            hashlib.sha256(response.content).hexdigest(),
            collabora["seccomp_sha256"],
            f"seccomp_sha256 is not the digest of {url}; read what changed in "
            "the profile, then pin the new digest",
        )
        self.assertEqual(
            _JAIL_SYSCALLS - permitted(json.loads(response.content)),
            set(),
            "the profile refuses these syscalls to a container without a "
            "capability, so coolwsd falls back to a weaker document jail",
        )

    def _unverified(self, url: str, reason: str) -> None:
        warning(
            f"{url} was not checked ({reason})",
            title="Collabora seccomp profile unverified",
            file=str(_SERVICES.relative_to(PROJECT_ROOT)),
        )
        raise unittest.SkipTest(f"{url} unverified")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
