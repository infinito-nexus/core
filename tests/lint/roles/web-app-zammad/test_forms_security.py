from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-zammad.test_forms_security"
)
_tasks = _unit._tasks
_index = _unit._index
_is_report = _unit._is_report
_is_write = _unit._is_write


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_store_is_read_and_reported_before_the_write(self) -> None:
        tasks = _tasks()
        read = _index(
            tasks,
            lambda task: (
                "settings.sql"
                in str(task.get("database_query", {}).get("query_file", ""))
            ),
        )
        report = _index(tasks, _is_report)
        write = _index(tasks, _is_write)
        self.assertLess(read, report)
        self.assertLess(report, write)


if __name__ == "__main__":
    unittest.main()
