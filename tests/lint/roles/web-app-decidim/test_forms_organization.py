from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles" / "web-app-decidim" / "tasks" / "01_setup.yml"
DRIFT = "tasks/utils/forms/drift.yml"
WRITES = (
    "ruby/ensure/organization.rb",
    "ruby/ensure/registration_mode.rb",
    "ruby/set_organization_host.rb",
    "ruby/configure_oidc.rb",
)


def _tasks() -> list[dict]:
    return DataLoader().load_from_file(str(TASKS), trusted_as_template=True)


def _stdin(task: dict) -> str:
    return str(task.get("args", {}).get("stdin", ""))


def _write(tasks: list[dict], script: str) -> int:
    return next(index for index, task in enumerate(tasks) if script in _stdin(task))


def _report(tasks: list[dict]) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if DRIFT in str(task.get("ansible.builtin.include_tasks", ""))
    )


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_store_is_read_and_reported_before_every_enforced_write(self) -> None:
        tasks = _tasks()
        read = next(
            index for index, task in enumerate(tasks) if "database_query" in task
        )
        report = _report(tasks)
        self.assertLess(read, report)
        for script in WRITES[1:]:
            with self.subTest(script=script):
                self.assertLess(report, _write(tasks, script))


if __name__ == "__main__":
    unittest.main()
