from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS

ROLE = PROJECT_ROOT / "roles/web-app-matomo"
TASKS = "addons/rebeloidc.yml"


def _forms() -> dict:
    return load_yaml_any(str(ROLE / ROLE_FILE_META_FORMS), default_if_missing={})


def _tasks() -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks" / TASKS), default_if_missing=[])


def _task(fragment: str) -> dict:
    return next(task for task in _tasks() if fragment in task["name"])


def _position(fragment: str) -> int:
    return next(i for i, task in enumerate(_tasks()) if fragment in task["name"])


class TestLock(unittest.TestCase):
    def test_every_field_names_its_setting(self):
        for field, spec in _forms()["rebeloidc"]["fields"].items():
            with self.subTest(field=field):
                self.assertEqual(f'[name="{field}"]', spec["selector"])


class TestConverge(unittest.TestCase):
    def test_the_drift_report_runs_between_the_read_and_the_write(self):
        self.assertLess(_position("Read the stored"), _position("Report the managed"))
        self.assertLess(
            _position("Report the managed"), _position("Converge the sign-in")
        )

    def test_the_read_and_the_write_hand_the_script_the_same_sections(self):
        read = _task("Read the stored")
        write = _task("Converge the sign-in")
        self.assertEqual(
            read["ansible.builtin.shell"]["stdin"],
            write["ansible.builtin.shell"]["stdin"],
        )
        self.assertEqual(
            read["ansible.builtin.shell"]["cmd"].replace(
                " -e MATOMO_CONFIG_MODE=read -e MATOMO_CONFIG_FORM_FIELDS", ""
            ),
            write["ansible.builtin.shell"]["cmd"],
        )
        self.assertEqual(read["no_log"], write["no_log"])


if __name__ == "__main__":
    unittest.main()
