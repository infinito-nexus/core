from __future__ import annotations

import importlib
import unittest

from utils.cache.applications import get_variants
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.variants import resolve_round
from utils.roles.mapping import ROLE_FILE_META_MCP

from . import PROJECT_ROOT

ROLES_DIR = str(PROJECT_ROOT / "roles")
mcp_oidc_providers = importlib.import_module(
    "plugins.lookup.mcp_oidc_providers"
).mcp_oidc_providers


def round_mcp(variant: dict, base: dict) -> dict:
    """
    Args:
        variant: the variant entry a round runs a role in.
        base: the role's own ``meta/mcp.yml``.

    Returns:
        The role's ``mcp`` block in that variant.
    """
    overrides = variant.get("mcp") or {}
    return {
        **base,
        **overrides,
        "adapter": {**(base.get("adapter") or {}), **(overrides.get("adapter") or {})},
    }


def conflicts(variants: dict, mcp_blocks: dict) -> tuple[dict[str, str], int]:
    """
    Args:
        variants: role -> its parsed variant list.
        mcp_blocks: role -> its ``meta/mcp.yml``.

    Returns:
        Round label -> the lookup's refusal of that round, and how many rounds
        opt in.
    """
    found: dict[str, str] = {}
    opting = 0
    for app, variant_list in sorted(variants.items()):
        for index in range(len(variant_list)):
            resolved = resolve_round(
                roles_dir=ROLES_DIR,
                round_index=index,
                primary_app_variants={app: index},
                variants_per_app=variants,
            )
            applications = {
                role: {"mcp": dict(mcp_blocks.get(role, {}))}
                for role in {*mcp_blocks, *resolved.include}
            }
            for role in resolved.include:
                applications[role]["mcp"] = round_mcp(
                    (variants.get(role) or [{}])[resolved.active_index.get(role, 0)]
                    or {},
                    mcp_blocks.get(role, {}),
                )
            groups = {role: ["round-host"] for role in resolved.include}
            try:
                opting += bool(mcp_oidc_providers(applications, groups, ()))
            except ValueError as refusal:
                opting += 1
                found[f"{app}#{index}"] = str(refusal)
    return found, opting


def repository_mcp_blocks() -> dict:
    blocks = {}
    for role in get_variants(roles_dir=ROLES_DIR, readonly=True):
        mcp = load_yaml_any(
            str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_MCP),
            default_if_missing={},
        )
        if isinstance(mcp, dict):
            blocks[role] = mcp
    return blocks


class TestMcpOidcRounds(unittest.TestCase):
    def test_no_round_demands_oidc_without_keycloak(self) -> None:
        variants = get_variants(roles_dir=ROLES_DIR, readonly=True)
        found, opting = conflicts(variants, repository_mcp_blocks())
        self.assertEqual({}, found)
        self.assertGreater(opting, 0, "no round runs oidc, so nothing is checked")

    def test_negative_control_a_demand_in_a_round_without_keycloak_is_caught(
        self,
    ) -> None:
        variants = get_variants(roles_dir=ROLES_DIR, readonly=True)
        blocks = repository_mcp_blocks()
        planted = {
            role: (
                {**mcp, "adapter": {**(mcp.get("adapter") or {}), "oidc": True}}
                if mcp.get("implementation") == "adapter"
                else mcp
            )
            for role, mcp in blocks.items()
        }
        found, _opting = conflicts(variants, planted)
        self.assertTrue(found)

    def test_negative_control_a_demand_outside_the_round_is_caught(self) -> None:
        variants = get_variants(roles_dir=ROLES_DIR, readonly=True)
        blocks = {
            **repository_mcp_blocks(),
            "web-app-outside": {"implementation": "adapter", "adapter": {"oidc": True}},
        }
        found, _opting = conflicts(variants, blocks)
        self.assertTrue(found)


if __name__ == "__main__":
    unittest.main()
