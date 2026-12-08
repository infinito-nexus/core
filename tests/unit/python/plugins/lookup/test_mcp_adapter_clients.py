"""Unit tests for ``plugins/lookup/mcp_adapter_clients.py`` and ``e2e_cli``."""

from __future__ import annotations

import importlib
import unittest
from unittest.mock import MagicMock, patch

from utils.cache.yaml import load_yaml_any
from utils.roles.e2e_cli import E2E_CLI_ROLE
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

clients_lookup = importlib.import_module("plugins.lookup.mcp_adapter_clients")
e2e_cli_lookup = importlib.import_module("plugins.lookup.e2e_cli")

APPLICATIONS = {
    role.name: {
        "services": load_yaml_any(
            str(role / ROLE_FILE_META_SERVICES), default_if_missing={}
        )
    }
    for role in sorted((PROJECT_ROOT / "roles").iterdir())
    if role.is_dir()
}


def run(name: str, terms: list[str], variables: dict) -> object:
    """Args:
        name: ``mcp_adapter_clients`` or ``e2e_cli``.
        terms: the lookup terms.
        variables: the play variables.

    Returns:
        The lookup's single result, over the real ``meta/services.yml`` of
        every role.
    """
    applications = MagicMock()
    applications.run.return_value = [APPLICATIONS]

    def get(plugin, **_kwargs):
        if plugin == "e2e_cli":
            probe = e2e_cli_lookup.LookupModule()
            probe._templar = None
            return probe
        return applications

    module = {"e2e_cli": e2e_cli_lookup, "mcp_adapter_clients": clients_lookup}[name]
    lookup = module.LookupModule()
    lookup._templar = None
    with patch.object(module.lookup_loader, "get", side_effect=get):
        return lookup.run(terms, variables=variables)[0]


class TestProbeAdmission(unittest.TestCase):
    def test_the_probe_is_admitted_exactly_when_the_play_runs_it(self):
        seen = set()
        for variables in (
            {"RUNTIME": "host"},
            {"RUNTIME": "host", "groups": {E2E_CLI_ROLE: ["host"]}},
            {"RUNTIME": "dev"},
        ):
            with self.subTest(variables=variables):
                runs = run("e2e_cli", [], variables)["runs"]
                clients = run("mcp_adapter_clients", ["web-app-gitea"], variables)
                self.assertEqual(runs, E2E_CLI_ROLE in clients)
                seen.add(runs)
        self.assertEqual({True, False}, seen)


if __name__ == "__main__":
    unittest.main()
