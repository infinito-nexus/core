from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from pathlib import Path

ROLE = PROJECT_ROOT / "roles" / "web-app-erpnext"
DESIGN_TASKS = ROLE / "tasks" / "05_design.yml"
ROUNDING_TASKS = ROLE / "tasks" / "06_rounding.yml"
DRIFT = "tasks/utils/forms/drift.yml"


def _forms() -> dict:
    return load_yaml_any(str(ROLE / ROLE_FILE_META_FORMS))


def _tasks(path: Path) -> list[dict]:
    return DataLoader().load_from_file(str(path), trusted_as_template=True)


def _index(tasks: list[dict], predicate) -> int:
    return next(index for index, task in enumerate(tasks) if predicate(task))


def _reports(task: dict) -> bool:
    return DRIFT in str(task.get("ansible.builtin.include_tasks", ""))


class TestTheRoundingIsPinnedAndLocked(unittest.TestCase):
    def test_the_pinned_method_is_one_frappe_offers(self) -> None:
        services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        spec = _forms()["system_rounding"]["fields"]["rounding_method"]
        self.assertIn(services["erpnext"]["rounding"]["method"], spec["enum"])


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_branding_is_read_and_reported_before_the_write(self) -> None:
        tasks = _tasks(DESIGN_TASKS)
        modes = [task.get("vars", {}).get("erpnext_design_mode") for task in tasks]
        report = _index(tasks, _reports)
        self.assertLess(modes.index("read"), report)
        self.assertLess(report, modes.index("converge"))

    def test_the_rounding_is_read_and_reported_before_the_write(self) -> None:
        tasks = _tasks(ROUNDING_TASKS)
        modes = [task.get("vars", {}).get("erpnext_rounding_mode") for task in tasks]
        report = _index(tasks, _reports)
        self.assertLess(modes.index("read"), report)
        self.assertLess(report, modes.index("converge"))


if __name__ == "__main__":
    unittest.main()
