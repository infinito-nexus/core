import importlib
import unittest
from unittest.mock import patch

module = importlib.import_module("plugins.lookup.mcp_adapter_clients")
mcp_adapter_clients = module.mcp_adapter_clients

PROVIDER = "web-app-gitea"


def applications(**clients):
    apps = {
        PROVIDER: {
            "mcp": {"implementation": "adapter", "direction": "server"},
            "services": {},
        }
    }
    for role, (auths, excluded) in clients.items():
        entity = role.removeprefix("web-app-")
        apps[role] = {
            "mcp": {"direction": "client", "supported_auths": auths},
            "services": {entity: {"mcp_consumer": True}},
        }
        if excluded:
            apps[PROVIDER]["services"][entity] = {"mcp_consumer": False}
    return apps


STATIC = ["bearer_token"]
TOKENS = ["bearer_token", "oidc"]
APPS = applications(
    **{
        "web-app-openwebui": (STATIC, False),
        "web-app-flowise": (STATIC, True),
        "web-app-hermes": (STATIC, False),
        "web-app-tokenclient": (TOKENS, False),
    }
)
DEPLOYED = {
    PROVIDER: ["h"],
    "web-app-openwebui": ["h"],
    "web-app-flowise": ["h"],
    "web-app-tokenclient": ["h"],
    "web-app-hermes": [],
}


class TestMcpAdapterClients(unittest.TestCase):
    def test_oidc_mode_keys_exactly_the_deployed_admitted_static_clients(self):
        self.assertEqual(
            ["web-app-openwebui"],
            mcp_adapter_clients(PROVIDER, APPS, DEPLOYED, (), oidc=True),
        )

    def test_bearer_mode_keys_every_deployed_admitted_client(self):
        self.assertEqual(
            ["web-app-openwebui", "web-app-tokenclient"],
            mcp_adapter_clients(PROVIDER, APPS, DEPLOYED, (), oidc=False),
        )

    def test_negative_control_ignoring_the_admission_keys_an_excluded_client(self):
        with patch.object(
            module,
            "derive_allowed_consumers",
            lambda provider, services: sorted(
                r for r, s in services.items() if r != provider
            ),
        ):
            keyed = mcp_adapter_clients(PROVIDER, APPS, DEPLOYED, (), oidc=True)
        self.assertIn("web-app-flowise", keyed)

    def test_an_undeployed_client_gets_no_key(self):
        self.assertNotIn(
            "web-app-hermes",
            mcp_adapter_clients(PROVIDER, APPS, DEPLOYED, (), oidc=False),
        )

    def test_a_client_outside_the_ephemeral_runs_closure_gets_no_key(self):
        closure = {PROVIDER, "web-app-tokenclient"}
        self.assertEqual(
            ["web-app-tokenclient"],
            mcp_adapter_clients(PROVIDER, APPS, DEPLOYED, closure, oidc=False),
        )

    def test_the_lookup_refuses_a_missing_mode(self):
        lookup = module.LookupModule()
        with self.assertRaises(module.AnsibleError):
            lookup.run([PROVIDER], variables={"groups": DEPLOYED})


if __name__ == "__main__":
    unittest.main()
