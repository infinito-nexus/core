from __future__ import annotations

import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-gitlab"
SCRIPT = ROLE / "files" / "ruby" / "apply_login_methods.rb"
TASKS = ROLE / "tasks" / "utils" / "login_methods.yml"
SQL = ROLE / "files" / "sql" / "select" / "application-settings.sql"
SINK = "GITLAB_APPLICATION_SETTINGS"
OBJSTORE = "GITLAB_OBJSTORE_ENABLED"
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

    def test_the_write_hands_the_sink_to_the_runner(self) -> None:
        write = next(task for task in _tasks() if SINK in task.get("environment", {}))
        self.assertIn(SINK, write["ansible.builtin.command"]["argv"])
        templar = Templar(
            loader=DataLoader(),
            variables={SINK: {"signup_enabled": False}},
        )
        self.assertEqual(
            {"signup_enabled": False},
            json.loads(templar.template(write["environment"][SINK])),
        )

    def test_the_write_hands_the_object_storage_state_to_the_runner(self) -> None:
        write = next(task for task in _tasks() if SINK in task.get("environment", {}))
        self.assertIn(OBJSTORE, write["ansible.builtin.command"]["argv"])
        for enabled, handed in ((True, "true"), (False, "false")):
            with self.subTest(enabled=enabled):
                templar = Templar(loader=DataLoader(), variables={OBJSTORE: enabled})
                self.assertEqual(
                    handed, templar.template(write["environment"][OBJSTORE])
                )

    def test_the_read_asks_for_exactly_the_sink_fields(self) -> None:
        read = next(task for task in _tasks() if "database_query" in task)
        templar = Templar(
            loader=DataLoader(),
            variables={
                SINK: {
                    "password_authentication_enabled_for_web": True,
                    "signup_enabled": False,
                },
            },
        )
        self.assertEqual(
            ["password_authentication_enabled_for_web", "signup_enabled"],
            json.loads(
                templar.template(read["database_query"]["named_args"]["fields"])
            ),
        )
        self.assertIn("%(fields)s", read_text(str(SQL)))

    def test_the_report_reads_what_the_store_returned(self) -> None:
        report = next(
            task
            for task in _tasks()
            if DRIFT in str(task.get("ansible.builtin.include_tasks", ""))
        )
        expression = report["vars"]["forms_drift_current"]["general"]
        for rows, current in (
            ([['{"signup_enabled": true}']], {"signup_enabled": True}),
            ([[""]], {}),
        ):
            with self.subTest(rows=rows):
                templar = Templar(
                    loader=DataLoader(),
                    variables={"gitlab_application_settings_stored": {"rows": rows}},
                )
                self.assertEqual(current, templar.template(expression))

    def test_every_sink_field_is_a_declared_field_of_the_general_form(self) -> None:
        forms = load_yaml_any(str(ROLE / ROLE_FILE_META_FORMS))
        self.assertEqual([SINK], forms["general"]["sinks"])
        self.assertEqual(
            {"password_authentication_enabled_for_web", "signup_enabled"},
            set(forms["general"]["fields"]),
        )


if __name__ == "__main__":
    unittest.main()
