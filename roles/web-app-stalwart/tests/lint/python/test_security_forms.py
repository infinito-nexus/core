from __future__ import annotations

import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

SECURITY_TASKS = PROJECT_ROOT / "roles" / "web-app-stalwart" / "tasks" / "security.yml"
DRIFT_TASKS = "tasks/utils/forms/drift.yml"
RESOLVE = "stalwart_ban_periods_current"
APPLY = "security/apply.yml"


def _tasks() -> list[dict]:
    return load_yaml_any(str(SECURITY_TASKS), default_if_missing=[])


def _index(fragment: str) -> int:
    return next(index for index, task in enumerate(_tasks()) if fragment in str(task))


class TestSecurityForms(unittest.TestCase):
    def test_the_drift_report_runs_after_the_read_and_before_the_apply(self) -> None:
        resolve = _index(RESOLVE)
        report = _index(DRIFT_TASKS)
        apply = _index(APPLY)
        self.assertLess(resolve, report)
        self.assertLess(report, apply)


if __name__ == "__main__":
    unittest.main()
