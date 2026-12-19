from __future__ import annotations

import importlib
import unittest

from utils.cache.applications import get_application_defaults
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_MCP

_unit = importlib.import_module(
    "tests.unit.python.roles.sys-svc-proxy.templates.test_mcp_edge_limits"
)
PUBLIC_ROLES = _unit.PUBLIC_ROLES


class TestTheHiddenPathIsTheOneTheAppServes(unittest.TestCase):
    def passthrough_roles(self) -> dict[str, dict]:
        found = {}
        for meta in (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_MCP}"):
            block = load_yaml(meta)
            if (block.get("adapter") or {}).get("type") == "mcp_passthrough":
                found[meta.parent.parent.name] = block
        return found

    def test_a_passthrough_provider_says_where_its_upstream_lives(self):
        """Either on the application's own vhost, or on a separate network."""
        for role, block in self.passthrough_roles().items():
            with self.subTest(role=role):
                adapter = block["adapter"]
                self.assertTrue(
                    adapter.get("upstream_path") or adapter.get("upstream_network"),
                    f"{role} declares neither upstream_path nor upstream_network, "
                    f"so nothing states whether its native surface is exposed",
                )


class TestPublicSurfacesAreCovered(unittest.TestCase):
    def test_the_pinned_roles_are_exactly_the_public_ones(self):
        """A new public surface must not reach the edge without these limits."""
        found = set()
        for meta in (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_MCP}"):
            if load_yaml(meta).get("exposure") == "public":
                found.add(meta.parent.parent.name)
        self.assertEqual(found, set(PUBLIC_ROLES))


def endpoint_roles() -> dict[str, dict]:
    """Return every role declaring an MCP endpoint path, by role name.

    ``enabled`` comes from the resolved defaults, not from the meta file: it is
    derived from the admitted clients and a role's own ``meta/mcp.yml`` carries
    it only when it overrides that.
    """
    defaults = get_application_defaults(roles_dir=PROJECT_ROOT / "roles")
    found = {}
    for meta in (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_MCP}"):
        role = meta.parent.parent.name
        block = dict(load_yaml(meta))
        if not (block.get("endpoint") or {}).get("path"):
            continue
        resolved = (defaults.get(role) or {}).get("mcp") or {}
        block["enabled"] = resolved.get("enabled")
        found[role] = block
    return found


class TestTheAppVhostServesOnlyPublicSurfaces(unittest.TestCase):
    """`vhost.conf.j2` serves the MCP path, or returns 404 for it.

    A surface reachable on the application's own public vhost while the
    service is off, or while its declared exposure is internal, is a surface
    nobody decided to publish. For an adapter-fronted provider it is worse
    than untidy: the adapter exists to narrow the upstream's tool set, and a
    publicly routed native path walks straight past it.
    """

    def served(self, block: dict) -> bool:
        return bool(block.get("enabled")) and block.get("exposure") == "public"

    def test_an_internal_surface_is_not_served_on_the_public_vhost(self):
        for role, block in endpoint_roles().items():
            if block.get("exposure") != "public":
                with self.subTest(role=role):
                    self.assertFalse(self.served(block))

    def test_the_adapter_fronted_provider_hides_its_native_path(self):
        """Reaching baserow's own endpoint would bypass the four-tool contract."""
        block = endpoint_roles()["web-app-baserow"]
        self.assertEqual("adapter_server", block["classification"])
        self.assertFalse(self.served(block))

    def test_a_disabled_surface_is_never_served(self):
        for role, block in endpoint_roles().items():
            if not block.get("enabled"):
                with self.subTest(role=role):
                    self.assertFalse(self.served(block))

    def test_the_public_roles_are_the_only_ones_served(self):
        served = {r for r, b in endpoint_roles().items() if self.served(b)}
        self.assertEqual(served, set(PUBLIC_ROLES))


if __name__ == "__main__":
    unittest.main()
