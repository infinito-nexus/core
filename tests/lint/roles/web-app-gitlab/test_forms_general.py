from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

TASKS = (
    PROJECT_ROOT / "roles" / "web-app-gitlab" / "tasks" / "utils" / "login_methods.yml"
)
SINK = "GITLAB_APPLICATION_SETTINGS"
DRIFT = "tasks/utils/forms/drift.yml"


def _tasks() -> list[dict]:
    return DataLoader().load_from_file(str(TASKS), trusted_as_template=True)


def _index(tasks: list[dict], predicate) -> int:
    return next(index for index, task in enumerate(tasks) if predicate(task))


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_store_is_read_and_reported_before_the_write(self) -> None:
        tasks = _tasks()
        read = _index(tasks, lambda task: "database_query" in task)
        report = _index(
            tasks,
            lambda task: DRIFT in str(task.get("ansible.builtin.include_tasks", "")),
        )
        write = _index(tasks, lambda task: SINK in task.get("environment", {}))
        self.assertLess(read, report)
        self.assertLess(report, write)


if __name__ == "__main__":
    unittest.main()
