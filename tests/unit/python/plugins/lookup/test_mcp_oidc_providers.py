import importlib
import unittest
from pathlib import Path

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_MCP

from . import PROJECT_ROOT

mcp_oidc_providers = importlib.import_module(
    "plugins.lookup.mcp_oidc_providers"
).mcp_oidc_providers

CLIENT_DIRECTIONS = ("client", "both")


def adapter(oidc=None):
    block = {"implementation": "adapter", "adapter": {"type": "mcp_passthrough"}}
    if oidc is not None:
        block["adapter"]["oidc"] = oidc
    return {"mcp": block}


def static_client():
    return {"mcp": {"direction": "client", "supported_auths": ["bearer_token"]}}


APPLICATIONS = {
    "web-app-gitea": adapter(oidc=True),
    "web-app-zammad": adapter(),
    "web-app-baserow": adapter(oidc=False),
    "web-app-chat": static_client(),
}
DEPLOYED = {
    "web-app-keycloak": ["auth"],
    "web-app-gitea": ["app"],
    "web-app-zammad": ["app"],
    "web-app-baserow": ["app"],
}
PLUGIN_WITH_OPT_IN = {"mcp": {"implementation": "plugin", "adapter": {"oidc": True}}}


def clients_without_auths(blocks):
    """
    Args:
        blocks: role name -> its ``meta/mcp.yml`` mapping.

    Returns:
        The client-capable roles that declare no ``supported_auths``, so the
        lookup could not recognise them as static-header clients.
    """
    return sorted(
        role
        for role, mcp in blocks.items()
        if mcp.get("direction") in CLIENT_DIRECTIONS and not mcp.get("supported_auths")
    )


def repository_mcp_blocks():
    blocks = {}
    for path in sorted(Path(PROJECT_ROOT, "roles").glob(f"*/{ROLE_FILE_META_MCP}")):
        mcp = load_yaml_any(str(path), default_if_missing={})
        if isinstance(mcp, dict):
            blocks[path.parent.parent.name] = mcp
    return blocks


class TestMcpOidcProviders(unittest.TestCase):
    def test_with_keycloak_every_adapter_runs_oidc_unless_it_opted_out(self):
        self.assertEqual(
            ["web-app-gitea", "web-app-zammad"],
            mcp_oidc_providers(APPLICATIONS, DEPLOYED, ()),
        )

    def test_negative_control_without_the_opt_out_the_provider_is_listed(self):
        applications = {**APPLICATIONS, "web-app-baserow": adapter()}
        self.assertIn("web-app-baserow", mcp_oidc_providers(applications, DEPLOYED, ()))

    def test_without_keycloak_every_adapter_stays_on_bearer(self):
        applications = {**APPLICATIONS, "web-app-gitea": adapter()}
        groups = {**DEPLOYED, "web-app-keycloak": []}
        self.assertEqual([], mcp_oidc_providers(applications, groups, ()))

    def test_a_static_client_no_longer_blocks_oidc(self):
        groups = {**DEPLOYED, "web-app-chat": ["app"]}
        self.assertEqual(
            ["web-app-gitea", "web-app-zammad"],
            mcp_oidc_providers(APPLICATIONS, groups, ()),
        )

    def test_a_quoted_opt_in_or_one_on_a_non_adapter_fails_naming_the_role(self):
        for role, block in (
            ("web-app-baserow", adapter(oidc="true")),
            ("web-app-moodle", PLUGIN_WITH_OPT_IN),
        ):
            with self.subTest(role=role):
                applications = {**APPLICATIONS, role: block}
                with self.assertRaises(ValueError) as refusal:
                    mcp_oidc_providers(applications, {**DEPLOYED, role: ["app"]}, ())
                self.assertIn(role, str(refusal.exception))

    def test_a_literal_false_on_an_adapter_is_accepted(self):
        applications = {**APPLICATIONS, "web-app-gitea": adapter(oidc=False)}
        self.assertEqual(
            ["web-app-zammad"], mcp_oidc_providers(applications, DEPLOYED, ())
        )

    def test_a_provider_that_is_not_deployed_is_not_listed(self):
        groups = {**DEPLOYED, "web-app-gitea": []}
        self.assertEqual(
            ["web-app-zammad"], mcp_oidc_providers(APPLICATIONS, groups, ())
        )

    def test_a_demanded_oidc_without_keycloak_fails_naming_the_provider(self):
        groups = {**DEPLOYED, "web-app-keycloak": []}
        with self.assertRaises(ValueError) as refusal:
            mcp_oidc_providers(APPLICATIONS, groups, ())
        self.assertIn("web-app-gitea", str(refusal.exception))

    def test_a_demand_of_an_undeployed_provider_without_keycloak_fails_too(self):
        groups = {"web-app-zammad": ["app"], "web-app-chat": ["app"]}
        with self.assertRaises(ValueError) as refusal:
            mcp_oidc_providers(APPLICATIONS, groups, ())
        self.assertIn("web-app-gitea", str(refusal.exception))

    def test_negative_control_without_a_demand_no_keycloak_passes(self):
        applications = {**APPLICATIONS, "web-app-gitea": adapter()}
        groups = {"web-app-zammad": ["app"], "web-app-chat": ["app"]}
        self.assertEqual([], mcp_oidc_providers(applications, groups, ()))

    def test_keycloak_outside_the_ephemeral_runs_closure_keeps_bearer(self):
        applications = {**APPLICATIONS, "web-app-gitea": adapter()}
        closure = {"web-app-gitea", "web-app-zammad"}
        self.assertEqual([], mcp_oidc_providers(applications, DEPLOYED, closure))

    def test_negative_control_the_inventory_alone_switches_to_oidc(self):
        applications = {**APPLICATIONS, "web-app-gitea": adapter()}
        self.assertEqual(
            ["web-app-gitea", "web-app-zammad"],
            mcp_oidc_providers(applications, DEPLOYED, ()),
        )

    def test_a_provider_outside_the_closure_is_not_listed(self):
        closure = {"web-app-keycloak", "web-app-zammad"}
        self.assertEqual(
            ["web-app-zammad"], mcp_oidc_providers(APPLICATIONS, DEPLOYED, closure)
        )

    def test_every_client_role_of_the_repository_declares_its_auths(self):
        self.assertEqual([], clients_without_auths(repository_mcp_blocks()))

    def test_negative_control_a_client_without_auths_is_caught(self):
        blocks = {**repository_mcp_blocks(), "web-app-silent": {"direction": "both"}}
        self.assertEqual(["web-app-silent"], clients_without_auths(blocks))


if __name__ == "__main__":
    unittest.main()
