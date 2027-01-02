# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, ClassVar
from unittest.mock import patch

from utils.roles.applications.variants import resolve_round

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

CHAT = "web-app-chat"
GATEWAY = "svc-ai-gateway"
SPEECH = "svc-ai-voice"
FLOW = "web-app-flow"
RIVAL = "web-app-rival"
LEAF = "web-app-leaf"

REGISTRY: dict[str, dict[str, str]] = {
    "chat": {"role": CHAT},
    "gateway": {"role": GATEWAY},
    "voice": {"role": SPEECH},
}

OFF = {"enabled": False, "shared": False}
ON = {"enabled": True, "shared": True}

SERVICES: dict[str, dict] = {
    CHAT: {"gateway": OFF},
    GATEWAY: {"voice": ON},
    SPEECH: {"voice": ON},
    FLOW: {"chat": ON},
    RIVAL: {"chat": ON},
    LEAF: {"chat": ON},
}

VARIANTS: dict[str, list[dict]] = {
    CHAT: [{}],
    GATEWAY: [{}],
    SPEECH: [{}],
    LEAF: [{}],
    FLOW: [{}, {"services": {"chat": {"services": {"gateway": ON}}}}],
    RIVAL: [{}, {"services": {"chat": {"services": {"gateway": OFF}}}}],
}


def _include(
    *, primary_apps: Sequence[str], services_overrides: Mapping[str, dict]
) -> tuple[str, ...]:
    found: list[str] = []
    waiting = list(primary_apps)
    while waiting:
        role = waiting.pop()
        if role in found:
            continue
        found.append(role)
        waiting.extend(
            REGISTRY[key]["role"]
            for key, entry in services_overrides.get(role, {}).items()
            if entry.get("enabled") and entry.get("shared")
        )
    return tuple(reversed(found))


def _merged(services: Mapping[str, dict], variant: Mapping[str, dict]) -> dict:
    return {
        **services,
        **{key: {**services.get(key, {}), **entry} for key, entry in variant.items()},
    }


class TestNestedServicesOfARound(unittest.TestCase):
    _tmp: ClassVar[TemporaryDirectory]
    roles_dir: ClassVar[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.roles_dir = str(Path(cls._tmp.name) / "roles")

    def setUp(self) -> None:
        self.enterContext(
            patch(
                "utils.roles.applications.variants._resolve_round_include",
                side_effect=_include,
            )
        )
        self.enterContext(
            patch(
                "utils.roles.applications.variant.services._merged_services",
                side_effect=lambda path, _index, variant: _merged(
                    SERVICES[path.parent.parent.name], variant
                ),
            )
        )
        self.enterContext(
            patch(
                "utils.roles.applications.variant.services."
                "build_service_registry_from_roles_dir",
                return_value=REGISTRY,
            )
        )

    def _round(self, *primary_apps: str):
        return resolve_round(
            roles_dir=self.roles_dir,
            round_index=1,
            primary_app_variants={
                app: min(1, len(VARIANTS[app]) - 1) for app in primary_apps
            },
            variants_per_app=VARIANTS,
        )

    def test_a_role_of_the_round_dictates_the_services_of_its_provider(self) -> None:
        resolved = self._round(FLOW)
        self.assertIs(True, resolved.services_overrides[CHAT]["gateway"]["enabled"])

    def test_what_a_role_dictates_pulls_its_own_dependencies_in(self) -> None:
        self.assertEqual({FLOW, CHAT, GATEWAY, SPEECH}, set(self._round(FLOW).include))

    def test_a_role_outside_the_round_dictates_nothing(self) -> None:
        resolved = self._round(LEAF)
        self.assertEqual({LEAF, CHAT}, set(resolved.include))
        self.assertIs(False, resolved.services_overrides[CHAT]["gateway"]["enabled"])

    def test_two_roles_that_disagree_do_not_meet_in_different_rounds(self) -> None:
        self.assertIn(GATEWAY, self._round(FLOW).include)
        self.assertNotIn(GATEWAY, self._round(RIVAL).include)


if __name__ == "__main__":
    unittest.main()
