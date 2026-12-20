from __future__ import annotations

import importlib
import unittest
from unittest.mock import MagicMock, patch

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.e2e_cli import E2E_CLI_ROLE
from utils.roles.mapping import ROLE_FILE_META_SERVICES

module = importlib.import_module("plugins.lookup.mcp_adapter_clients")
e2e_cli_lookup = importlib.import_module("plugins.lookup.e2e_cli")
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

REAL_APPLICATIONS = {
    role.name: {
        "services": load_yaml_any(
            str(role / ROLE_FILE_META_SERVICES), default_if_missing={}
        )
    }
    for role in sorted((PROJECT_ROOT / "roles").iterdir())
    if role.is_dir()
}


def run(name: str, terms: list[str], variables: dict) -> object:
    """
    Args:
        name: ``mcp_adapter_clients`` or ``e2e_cli``.
        terms: the lookup terms.
        variables: the play variables.

    Returns:
        The lookup's single result, over the real ``meta/services.yml`` of
        every role, in ``bearer`` mode on a persistent host.
    """
    stub = MagicMock()
    stub.run.return_value = [REAL_APPLICATIONS]
    deployment = MagicMock()
    deployment.run.return_value = [{"ephemeral": False, "whitelist": []}]

    def get(plugin, **_kwargs):
        if plugin == "e2e_cli":
            probe = e2e_cli_lookup.LookupModule()
            probe._templar = None
            return probe
        if plugin == "deployment":
            return deployment
        return stub

    owner = {"e2e_cli": e2e_cli_lookup, "mcp_adapter_clients": module}[name]
    lookup = owner.LookupModule()
    lookup._templar = None
    lookup._loader = None
    kwargs = {"oidc": False} if name == "mcp_adapter_clients" else {}
    with patch.object(owner.lookup_loader, "get", side_effect=get):
        return lookup.run(terms, variables={"groups": {}, **variables}, **kwargs)[0]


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


class TestProbeAdmission(unittest.TestCase):
    def test_the_probe_joins_only_while_the_play_runs_it_in_bearer_mode(self):
        for oidc, probe_runs, admitted in (
            (False, True, True),
            (False, False, False),
            (True, True, False),
        ):
            with self.subTest(oidc=oidc, probe_runs=probe_runs):
                clients = mcp_adapter_clients(
                    PROVIDER, APPS, DEPLOYED, (), oidc=oidc, probe_runs=probe_runs
                )
                self.assertEqual(admitted, E2E_CLI_ROLE in clients)
                self.assertEqual(sorted(clients), clients)

    def test_the_probe_is_admitted_exactly_when_the_play_runs_it(self):
        seen = set()
        for variables in (
            {"RUNTIME": "host"},
            {"RUNTIME": "host", "groups": {E2E_CLI_ROLE: ["host"]}},
            {"RUNTIME": "dev"},
        ):
            with self.subTest(variables=variables):
                runs = run("e2e_cli", [], variables)["runs"]
                clients = run("mcp_adapter_clients", [PROVIDER], variables)
                self.assertEqual(runs, E2E_CLI_ROLE in clients)
                seen.add(runs)
        self.assertEqual({True, False}, seen)


if __name__ == "__main__":
    unittest.main()
