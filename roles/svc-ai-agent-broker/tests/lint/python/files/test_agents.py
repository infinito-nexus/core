from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

AGENT_ROLES_DIR = PROJECT_ROOT / "agents" / "roles"
BROKER = PROJECT_ROOT / "roles" / "svc-ai-agent-broker"


def real_role_runtimes() -> dict[str, str]:
    return {
        path.parent.name: load_yaml_any(str(path))["runtime"]
        for path in sorted(AGENT_ROLES_DIR.glob("*/agent.yml"))
    }


class TestProfileCatalog(unittest.TestCase):
    def test_the_broker_env_carries_every_agent_role_and_its_runtime(self) -> None:
        variables = load_yaml_any(str(BROKER / ROLE_FILE_VARS_MAIN))
        collected = {
            role: {"runtime": runtime, "lifecycle": "on_demand"}
            for role, runtime in real_role_runtimes().items()
        }
        rendered = Templar(
            loader=DataLoader(), variables={"vm_capacity_agents": collected}
        ).template(trust_as_template(variables["AGENT_BROKER_ROLE_RUNTIMES"]))
        self.assertEqual(rendered, real_role_runtimes())


if __name__ == "__main__":
    unittest.main()
