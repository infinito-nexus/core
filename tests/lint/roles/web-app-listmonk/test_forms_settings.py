from __future__ import annotations

import importlib
import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-listmonk.test_forms_settings"
)
PREFIXES = _unit.PREFIXES
_forms = _unit._forms
_vars = _unit._vars

ROLE = PROJECT_ROOT / "roles" / "web-app-listmonk"
FORMS = ROLE / ROLE_FILE_META_FORMS
VARS = ROLE / ROLE_FILE_VARS_MAIN
TASKS = ROLE / "tasks" / "02_manager_ops.yml"
DRIFT = "tasks/utils/forms/drift.yml"
PREFIXED = "LISTMONK_PREFIXED_FORMS"


def _tasks() -> list[dict]:
    return DataLoader().load_from_file(str(TASKS), trusted_as_template=True)


def _index(tasks: list[dict], predicate) -> int:
    return next(index for index, task in enumerate(tasks) if predicate(task))


def _reads(task: dict) -> bool:
    return "managed_settings.sql" in str(task.get("ansible.builtin.shell", {}))


def _reports(task: dict) -> bool:
    return DRIFT in str(task.get("ansible.builtin.include_tasks", ""))


def _applies(task: dict) -> bool:
    return "apply_settings.sql.j2" in str(task.get("ansible.builtin.shell", {}))


class TestTheFormsFile(unittest.TestCase):
    def test_each_prefixed_field_is_the_setting_its_selector_names(self) -> None:
        forms = load_yaml_any(str(FORMS))
        prefixed = load_yaml_any(str(VARS))[PREFIXED]
        self.assertTrue(prefixed)
        for form, entry in prefixed.items():
            for field, spec in forms[form]["fields"].items():
                with self.subTest(form=form, field=field):
                    self.assertIn(
                        f'[name="{entry["prefix"]}{field}"]', spec["selector"]
                    )


class TestTheWriteReadsTheSinks(unittest.TestCase):
    def test_no_managed_field_is_written_outside_its_sink(self) -> None:
        variables = _vars()
        forms = _forms()
        managed = {
            PREFIXES[form] + field
            for form in PREFIXES
            for field in forms[form]["fields"]
        }
        written = {
            setting["key"]
            for entries in variables.values()
            if isinstance(entries, list)
            for setting in entries
            if isinstance(setting, dict) and "key" in setting
        }
        self.assertEqual(set(), managed & written)


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_store_is_read_and_reported_before_the_write(self) -> None:
        tasks = _tasks()
        self.assertLess(_index(tasks, _reads), _index(tasks, _reports))
        self.assertLess(_index(tasks, _reports), _index(tasks, _applies))


if __name__ == "__main__":
    unittest.main()
