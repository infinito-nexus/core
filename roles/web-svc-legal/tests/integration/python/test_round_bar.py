from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from utils.cache.applications import get_variants
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.design.spec import UI_PREFIXES
from utils.legal.native import NO_ROUTE, route_of
from utils.roles.applications.variants import resolve_round
from utils.roles.mapping import ROLE_FILE_META_LEGAL

if TYPE_CHECKING:
    from utils.roles.applications.variants import ResolvedRound

ROLES = PROJECT_ROOT / "roles"
LEGAL = "web-svc-legal"
BAR = "menu"


def _needs_the_bar(role: str) -> bool:
    legal = load_yaml_any(str(ROLES / role / ROLE_FILE_META_LEGAL))
    return (
        role.startswith(UI_PREFIXES)
        and "native_entry" in legal
        and route_of(legal) == NO_ROUTE
    )


def sites_without_the_bar(settled: ResolvedRound) -> list[str]:
    """
    Args:
        settled: one round of the deploy matrix.

    Returns:
        ``<role>#<variant>`` for every deployed role that needs the platform
        bar and whose variant switches it off.
    """
    return [
        f"{role}#{settled.active_index[role]}"
        for role in settled.include
        if (settled.services_overrides.get(role, {}).get(BAR) or {}).get("enabled")
        is False
        and _needs_the_bar(role)
    ]


class TestRoundBar(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.variants = get_variants(roles_dir=str(ROLES), readonly=True)

    def _round(self, role: str, index: int) -> ResolvedRound:
        return resolve_round(
            roles_dir=str(ROLES),
            round_index=index,
            primary_app_variants={role: index},
            variants_per_app=self.variants,
        )

    def test_no_round_with_the_legal_pages_leaves_a_site_without_legal_links(
        self,
    ) -> None:
        findings = []
        for role, entries in sorted(self.variants.items()):
            for index in range(len(entries)):
                settled = self._round(role, index)
                if LEGAL in settled.include and (
                    bare := sites_without_the_bar(settled)
                ):
                    findings.append(f"{role}#{index} deploys {', '.join(bare)}")
        self.assertEqual(
            findings,
            [],
            "the deploy check of web-svc-legal refuses these rounds; switch "
            "services.menu on in the named variants or pin another variant",
        )


if __name__ == "__main__":
    unittest.main()
