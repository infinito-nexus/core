from __future__ import annotations

import importlib
import unittest

from ansible.parsing.dataloader import DataLoader

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-wazuh.test_managed_security"
)
ROLE = _unit.ROLE
CORE = ROLE / "tasks" / "00_core.yml"
DRIFT = "tasks/utils/forms/drift.yml"


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_read_and_the_report_run_before_the_render(self) -> None:
        tasks = DataLoader().load_from_file(str(CORE), trusted_as_template=True)

        def index(predicate) -> int:
            return next(i for i, task in enumerate(tasks) if predicate(task))

        read = index(lambda task: "ansible.builtin.slurp" in task)
        report = index(
            lambda task: DRIFT in str(task.get("ansible.builtin.include_tasks", ""))
        )
        render = index(
            lambda task: (
                "stack_host_template" in task
                and "roles_mapping.yml" in task.get("loop", [])
            )
        )
        self.assertLess(read, report)
        self.assertLess(report, render)


if __name__ == "__main__":
    unittest.main()
