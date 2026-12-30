from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

CORE = PROJECT_ROOT / "roles" / "web-app-grafana" / "tasks" / "00_core.yml"
ENV_DRIFT = "tasks/utils/forms/env.yml"
DRIFT = "tasks/utils/forms/drift.yml"


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def _tasks(self) -> list[dict]:
        return DataLoader().load_from_file(str(CORE), trusted_as_template=True)

    def _index(self, predicate) -> int:
        return next(
            index for index, task in enumerate(self._tasks()) if predicate(task)
        )

    def test_the_env_drift_runs_before_the_stack_renders_the_env_file(self) -> None:
        drift = self._index(lambda task: ENV_DRIFT in str(task))
        stack = self._index(
            lambda task: (
                task.get("include_role", {}).get("tasks_from") == "consumer/back.yml"
            )
        )
        self.assertLess(drift, stack)

    def test_the_provisioning_drift_runs_before_the_render(self) -> None:
        read = self._index(lambda task: "ansible.builtin.slurp" in task)
        report = self._index(
            lambda task: DRIFT in str(task.get("ansible.builtin.include_tasks", ""))
        )
        render = self._index(lambda task: "render_replicated_templates" in str(task))
        self.assertLess(read, report)
        self.assertLess(report, render)


if __name__ == "__main__":
    unittest.main()
