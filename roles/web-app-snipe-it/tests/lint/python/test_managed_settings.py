from __future__ import annotations

import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-snipe-it"
APPLIER = ROLE / "files/php/apply/settings.php"
DRIFT = "{{ lookup('path_absolute', 'tasks/utils/forms/drift.yml') }}"
COLUMN_WRITE = re.compile(r"->([a-z_]+)\s*=(?!=)")


def _forms() -> dict:
    return load_yaml_any(str(ROLE / ROLE_FILE_META_FORMS), default_if_missing={})


def _tasks(name: str) -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks" / name), default_if_missing=[])


def _task(name: str, fragment: str) -> dict:
    return next(task for task in _tasks(name) if fragment in task["name"])


def _position(name: str, fragment: str) -> int:
    return next(i for i, task in enumerate(_tasks(name)) if fragment in task["name"])


class TestApplier(unittest.TestCase):
    def test_the_applier_writes_only_through_its_input(self):
        self.assertEqual([], COLUMN_WRITE.findall(read_text(str(APPLIER))))


class TestConverge(unittest.TestCase):
    CASES = (
        ("02_ldap.yml", "LDAP", "ldap"),
        ("04_sso.yml", "remote user", "remote_user"),
    )

    def test_the_drift_report_runs_between_the_read_and_the_write(self):
        for tasks, label, _form in self.CASES:
            with self.subTest(tasks=tasks):
                self.assertLess(
                    _position(tasks, f"read the stored {label} settings"),
                    _position(tasks, f"report the managed {label} settings"),
                )
                self.assertLess(
                    _position(tasks, f"report the managed {label} settings"),
                    _position(tasks, f"write the managed {label} settings"),
                )

    def test_the_drift_report_names_the_form_the_read_covers(self):
        for tasks, label, form in self.CASES:
            with self.subTest(tasks=tasks):
                task = _task(tasks, f"report the managed {label} settings")
                self.assertEqual(DRIFT, task["include_tasks"])
                register = _task(tasks, f"read the stored {label} settings")["register"]
                self.assertEqual(
                    f"{{{{ {{'{form}': {register}.stdout | from_json}} }}}}",
                    task["vars"]["forms_drift_current"],
                )

    def test_the_write_reports_its_change(self):
        for tasks, label, _form in self.CASES:
            with self.subTest(tasks=tasks):
                write = _task(tasks, f"write the managed {label} settings")
                self.assertEqual(
                    f"{write['register']}.stdout | trim == 'changed'",
                    write["changed_when"],
                )

    def test_the_remote_user_caches_clear_only_after_a_write(self):
        task = _task("04_sso.yml", "clear Laravel caches")
        written = _task("04_sso.yml", "write the managed remote user settings")
        self.assertEqual(f"{written['register']} is changed", task["when"])

    def test_the_ldap_caches_clear_only_after_a_write_or_a_credential_change(self):
        written = _task("02_ldap.yml", "write the managed LDAP settings")["register"]
        credential = _task("02_ldap.yml", "apply the LDAP port and bind credential")
        self.assertEqual(
            f"{credential['register']}.stdout | trim == 'changed'",
            credential["changed_when"],
        )
        self.assertEqual(
            f"{written} is changed or {credential['register']} is changed",
            _task("02_ldap.yml", "clear Laravel caches")["when"],
        )


class TestFieldMap(unittest.TestCase):
    def test_every_profile_column_is_a_field_of_the_ldap_form(self):
        columns = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[
            "SNIPE_IT_LDAP_PROFILE_USER_COLUMNS"
        ]
        self.assertLessEqual(set(columns), set(_forms()["ldap"]["fields"]))


if __name__ == "__main__":
    unittest.main()
