from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CORE_TASKS = PROJECT_ROOT / "roles" / "web-app-lam" / "tasks" / "00_core.yml"


class TestConfigForm(unittest.TestCase):
    def test_the_drift_report_runs_before_the_container_start(self) -> None:
        tasks = load_yaml_any(str(CORE_TASKS), default_if_missing=[])
        names = [
            str(task.get("ansible.builtin.include_tasks") or task.get("include_role"))
            for task in tasks
        ]
        drift = names.index("01_forms_drift.yml")
        stack = next(index for index, name in enumerate(names) if "svc-stack" in name)
        self.assertLess(drift, stack)


if __name__ == "__main__":
    unittest.main()
