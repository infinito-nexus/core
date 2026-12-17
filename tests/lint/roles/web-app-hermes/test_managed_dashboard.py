from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MCP

TASKS = PROJECT_ROOT / "roles/web-app-hermes" / ROLE_FILE_TASKS_MCP


class TestManagedDashboard(unittest.TestCase):
    def test_the_drift_is_reported_before_the_render(self) -> None:
        names = [task["name"] for task in load_yaml_any(str(TASKS))]
        read = next(i for i, name in enumerate(names) if "Read the managed" in name)
        report = next(i for i, name in enumerate(names) if "Report the managed" in name)
        render = next(i for i, name in enumerate(names) if "Render the Hermes" in name)
        self.assertLess(read, report)
        self.assertLess(report, render)


if __name__ == "__main__":
    unittest.main()
