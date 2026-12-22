from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import MagicMock, patch

from ansible.errors import AnsibleError

from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

PROVIDER = "web-app-gitea"
FIREWALL = {
    "reader": {"allow": [f"mcp({PROVIDER}/list_repos):read"]},
    "elsewhere": {"allow": ["mcp(web-app-gitlab/list_projects):read"]},
}


def _load(name):
    path = PROJECT_ROOT / f"plugins/lookup/{name}.py"
    spec = importlib.util.spec_from_file_location(f"lookup_{name}", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Templar:
    available_variables: ClassVar[dict] = {}


def write_agents(root: Path, firewall_roles: dict, codes: dict) -> Path:
    """
    Args:
        root: an empty directory.
        firewall_roles: agent role to its ``firewall_roles``.
        codes: agent role to its account code.

    Returns:
        An ``agents`` directory holding those roles.
    """
    agents = root / "agents"
    (agents / "firewall").mkdir(parents=True)
    dump_yaml(agents / "firewall" / "roles.yml", FIREWALL)
    dump_yaml(agents / "codes.yml", codes)
    for role, names in firewall_roles.items():
        (agents / "roles" / role).mkdir(parents=True)
        dump_yaml(
            agents / "roles" / role / "agent.yml",
            {"runtime": "hermes", "firewall_roles": names},
        )
    return agents


class TestMcpAgentPolicies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = _load("mcp_agent_policies")
        cls.agent_config = _load("agent_config")

    def run_lookup(self, agents: Path, inventory: dict | None = None):
        lookup = self.module.LookupModule()
        lookup._templar = _Templar()
        lookup._loader = MagicMock()
        config = self.agent_config.LookupModule()
        with patch.object(self.module.lookup_loader, "get", return_value=config):
            return lookup.run(
                [PROVIDER], variables={"agents": inventory or {}}, agents_dir=agents
            )[0]

    def test_each_agent_with_rules_on_the_provider_gets_its_policy(self):
        with tempfile.TemporaryDirectory() as root:
            agents = write_agents(
                Path(root),
                {"maintainer": ["reader"], "designer": ["elsewhere"]},
                {"maintainer": "mant", "designer": "desg"},
            )
            policies = self.run_lookup(agents)
        self.assertEqual(["mant"], list(policies))
        self.assertEqual(
            [f"{PROVIDER}/list_repos"],
            [rule["target"] for rule in policies["mant"]["allow"]],
        )

    def test_an_inventory_override_narrows_the_rendered_policy(self):
        with tempfile.TemporaryDirectory() as root:
            agents = write_agents(
                Path(root), {"maintainer": ["reader"]}, {"maintainer": "mant"}
            )
            policies = self.run_lookup(
                agents, {"maintainer": {"firewall_roles": ["elsewhere"]}}
            )
        self.assertEqual({}, policies)

    def test_an_agent_with_rules_but_no_code_refuses_to_render(self):
        with tempfile.TemporaryDirectory() as root:
            agents = write_agents(Path(root), {"maintainer": ["reader"]}, {})
            with self.assertRaises(AnsibleError):
                self.run_lookup(agents)


if __name__ == "__main__":
    unittest.main()
