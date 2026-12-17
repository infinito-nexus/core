from __future__ import annotations

import re
import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
MIGRATE_TASKS = ROLE / "tasks" / "store_guard" / "migrate.yml"
SCRIPT = ROLE / "files" / "shell" / "migrate_v016.sh"
VARS = ROLE / ROLE_FILE_VARS_MAIN

MIGRATION_TASK = "upgrade to final"
IMAGE = "stalwartlabs/stalwart-migrate:1.0.0"


def _migration_task() -> dict:
    tasks = load_yaml_any(str(MIGRATE_TASKS), default_if_missing=[])
    return next(task for task in tasks if MIGRATION_TASK in task["name"])


def _seconds(value, variables: dict) -> int:
    reference = re.fullmatch(r"\{\{\s*(\w+)\s*\}\}", str(value).strip())
    if reference:
        value = variables[reference.group(1)]
    scaled = re.fullmatch(
        r"\{\{\s*lookup\('timeout',\s*(\d+)\)\s*\|\s*int\s*\}\}", str(value).strip()
    )
    return int(scaled.group(1)) if scaled else int(value)


def _is_polled_job(task: dict, variables: dict) -> bool:
    """Whether the task runs as an async job the play waits for within a budget.

    Args:
        task: the task as loaded from YAML.
        variables: the role's vars, to resolve the async and poll references.
    """
    if "async" not in task or "poll" not in task:
        return False
    budget = _seconds(task["async"], variables)
    poll = _seconds(task["poll"], variables)
    return 0 < poll < budget


class TestTheMigrationOutlivesItsSshConnection(unittest.TestCase):
    def setUp(self):
        self.variables = load_yaml_any(str(VARS), default_if_missing={})
        self.task = _migration_task()

    def test_the_migration_runs_as_a_polled_async_job(self):
        self.assertTrue(_is_polled_job(self.task, self.variables))

    def test_the_budget_is_bounded_and_scales_with_the_timeout_factor(self):
        self.assertRegex(
            self.variables["STALWART_MIGRATE_ASYNC_TIME"], r"lookup\('timeout',"
        )
        self.assertGreater(_seconds(self.task["async"], self.variables), 3600)

    def test_a_plain_command_is_not_a_polled_job(self):
        plain = {
            key: value
            for key, value in self.task.items()
            if key not in ("async", "poll")
        }
        self.assertFalse(_is_polled_job(plain, self.variables))

    def test_fire_and_forget_is_not_a_polled_job(self):
        self.assertFalse(_is_polled_job({**self.task, "poll": 0}, self.variables))


if __name__ == "__main__":
    unittest.main()
