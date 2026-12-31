"""External because only the live repository of the vendor shows whether the pinned profile still is the file the role downloads: raw.githubusercontent.com."""

from __future__ import annotations

import hashlib
import json
import unittest

import requests
from ansible.plugins.filter.core import regex_replace
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.annotations.message import warning
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

_ROLE = PROJECT_ROOT / "roles/web-svc-collabora"
_SERVICES = _ROLE / ROLE_FILE_META_SERVICES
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
    """
    Args:
        image_version: the pinned version of the image.

    Returns:
        The address the role downloads the profile from, by the expressions of
        its own variables.
    """
    role_vars = load_yaml_any(str(_ROLE / ROLE_FILE_VARS_MAIN))
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["regex_replace"] = regex_replace
    known = {
        "application_id": role_vars["application_id"],
        "lookup": lambda *_terms: image_version,
    }
    for name in ("COLLABORA_SECCOMP_TAG", "COLLABORA_SECCOMP_URL"):
        with_literal_backslashes = role_vars[name].replace("\\", "\\\\")
        known[name] = environment.from_string(with_literal_backslashes).render(known)
    return known["COLLABORA_SECCOMP_URL"]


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
