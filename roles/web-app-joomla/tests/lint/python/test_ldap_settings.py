from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles/web-app-joomla"
TASKS = "10_ldap.yml"


def _tasks() -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks" / TASKS), default_if_missing=[])


def _task(fragment: str) -> dict:
    return next(task for task in _tasks() if fragment in task["name"])


def _position(fragment: str) -> int:
    return next(i for i, task in enumerate(_tasks()) if fragment in task["name"])


class TestConverge(unittest.TestCase):
    def test_the_drift_report_runs_between_the_read_and_the_write(self):
        self.assertLess(_position("Read the stored"), _position("Report the"))
        self.assertLess(_position("Report the"), _position("Converge the core LDAP"))

    def test_the_read_and_the_write_hand_the_script_the_same_input(self):
        read = _task("Read the stored")
        write = _task("Converge the core LDAP")
        self.assertNotEqual(
            read["ansible.builtin.shell"], write["ansible.builtin.shell"]
        )
        self.assertEqual(
            read["ansible.builtin.shell"].replace(
                "J_LDAP_MODE=read", "J_LDAP_MODE=write"
            ),
            write["ansible.builtin.shell"],
        )
        self.assertEqual(read["args"], write["args"])
        self.assertEqual(read["no_log"], write["no_log"])


if __name__ == "__main__":
    unittest.main()
