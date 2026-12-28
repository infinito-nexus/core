from __future__ import annotations

import unittest
from typing import Any

from utils.cache.yaml import load_yaml_any
from utils.design.spec import UI_PREFIXES
from utils.legal.roles import has_web_face
from utils.roles.mapping import ROLE_FILE_META_LEGAL, ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

PROVIDER = "web-svc-menu"
SERVICE = "menu"
FLAG = "{{ 'web-svc-menu' in group_names }}"
NO_ENTRY = "none"


def menu_findings(
    role: str, services: dict[str, Any], legal: dict[str, Any] | None
) -> list[str]:
    """
    Args:
        role: the role name, used in the messages.
        services: the role's parsed ``meta/services.yml``.
        legal: the role's parsed ``meta/legal.yml``; ``None`` without one.

    Returns:
        One message per broken rule; empty when the role carries the bar
        correctly or pins it off next to a native legal entry.
    """
    entry = services.get(SERVICE)
    if not isinstance(entry, dict):
        return [f"{role}: {ROLE_FILE_META_SERVICES} declares no '{SERVICE}' entry"]
    findings = []
    if not isinstance(entry.get("folded"), bool):
        findings.append(f"{role}: services.{SERVICE}.folded must be true or false")
    flags = (entry.get("enabled"), entry.get("shared"))
    if flags == (False, False):
        route = ((legal or {}).get("native_entry") or {}).get("route")
        if route in (None, NO_ENTRY):
            findings.append(
                f"{role}: pins services.{SERVICE} off but {ROLE_FILE_META_LEGAL} "
                "declares no native legal entry (native_entry.route)"
            )
    elif flags != (FLAG, FLAG):
        findings.append(
            f"{role}: services.{SERVICE}.enabled and .shared must both read "
            f"{FLAG!r}, or both be false"
        )
    return findings


class TestMenuService(unittest.TestCase):
    def test_every_web_face_carries_the_bar(self) -> None:
        findings: list[str] = []
        for role_dir in sorted(
            p for p in (PROJECT_ROOT / "roles").iterdir() if p.is_dir()
        ):
            role = role_dir.name
            if role == PROVIDER or not role.startswith(UI_PREFIXES):
                continue
            if not has_web_face(role_dir):
                continue
            services = load_yaml_any(
                str(role_dir / ROLE_FILE_META_SERVICES), default_if_missing={}
            )
            legal = load_yaml_any(
                str(role_dir / ROLE_FILE_META_LEGAL), default_if_missing=None
            )
            findings += menu_findings(role, services or {}, legal)
        if findings:
            self.fail(
                "Platform bar coverage:\n" + "\n".join(f"- {f}" for f in findings)
            )


class TestMenuFindings(unittest.TestCase):
    def test_the_default_entry_passes(self) -> None:
        services = {SERVICE: {"enabled": FLAG, "shared": FLAG, "folded": False}}
        self.assertEqual(menu_findings("web-app-x", services, None), [])

    def test_a_missing_entry_is_reported(self) -> None:
        self.assertEqual(len(menu_findings("web-app-x", {}, None)), 1)

    def test_pinned_off_needs_a_native_entry(self) -> None:
        services = {SERVICE: {"enabled": False, "shared": False, "folded": False}}
        cases = {
            "no legal file": (None, 1),
            "no route": ({"native_entry": {}}, 1),
            "route none": ({"native_entry": {"route": NO_ENTRY, "reason": "x"}}, 1),
            "route setting": ({"native_entry": {"route": "setting"}}, 0),
        }
        for name, (legal, expected) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(
                    len(menu_findings("web-app-x", services, legal)), expected
                )

    def test_another_gate_or_a_missing_fold_is_reported(self) -> None:
        services = {SERVICE: {"enabled": True, "shared": True}}
        self.assertEqual(len(menu_findings("web-app-x", services, None)), 2)


if __name__ == "__main__":
    unittest.main()
