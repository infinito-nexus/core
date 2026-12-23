from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "roles.web-app-zammad.tests.unit.python.test_forms_ldap_email"
)
_steps = _unit._steps
_index = _unit._index
_writes = _unit._writes

DRIFT = "tasks/utils/forms/drift.yml"


def _reads(sql: str):
    return lambda task: sql in str(task.get("database_query", {}).get("query_file", ""))


def _reports(form: str):
    return lambda task: (
        DRIFT in str(task.get("ansible.builtin.include_tasks", ""))
        and form in task.get("vars", {}).get("forms_drift_current", {})
    )


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_each_form_is_read_and_reported_before_its_write(self) -> None:
        tasks = _steps()
        for sql, form, script in (
            ("ldap-source.sql", "ldap", "ldap_source.rb"),
            ("email-channel.sql", "email", "email_channel.rb"),
        ):
            with self.subTest(form=form):
                read = _index(tasks, _reads(sql))
                report = _index(tasks, _reports(form))
                write = _index(tasks, _writes(script))
                self.assertLess(read, report)
                self.assertLess(report, write)
                self.assertEqual(
                    {str(tasks[write]["when"])},
                    {str(tasks[read]["when"]), str(tasks[report]["when"])},
                )


if __name__ == "__main__":
    unittest.main()
