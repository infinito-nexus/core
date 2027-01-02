from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CORE = PROJECT_ROOT / "roles" / "web-app-openwebui" / "tasks" / "00_core.yml"
ENV_DRIFT = "tasks/utils/forms/env.yml"


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_env_drift_runs_before_the_stack_renders_the_env_file(self) -> None:
        tasks = DataLoader().load_from_file(str(CORE), trusted_as_template=True)
        drift = next(i for i, task in enumerate(tasks) if ENV_DRIFT in str(task))
        stack = next(
            i
            for i, task in enumerate(tasks)
            if task.get("include_role", {}).get("name") == "svc-stack"
        )
        self.assertLess(drift, stack)

    def test_the_tool_server_drift_runs_before_the_stack_renders(self) -> None:
        names = [str(task.get("name")) for task in load_yaml_any(str(CORE))]
        read = next(i for i, name in enumerate(names) if "Read the MCP tool" in name)
        report = next(
            i for i, name in enumerate(names) if "Report the MCP tool" in name
        )
        stack = next(i for i, name in enumerate(names) if "load docker" in name)
        self.assertLess(read, report)
        self.assertLess(report, stack)


if __name__ == "__main__":
    unittest.main()
