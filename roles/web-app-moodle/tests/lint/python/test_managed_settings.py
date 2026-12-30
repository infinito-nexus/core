from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles/web-app-moodle"
UTIL = "utils/plugin/form.yml"


def _tasks(name: str) -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks" / name), default_if_missing=[])


def _task(name: str, fragment: str) -> dict:
    return next(task for task in _tasks(name) if fragment in task["name"])


def _position(name: str, fragment: str) -> int:
    return next(i for i, task in enumerate(_tasks(name)) if fragment in task["name"])


class TestPluginForm(unittest.TestCase):
    def test_the_drift_report_runs_between_the_read_and_the_write(self):
        self.assertLess(
            _position(UTIL, "Read the stored"), _position(UTIL, "Report the")
        )
        self.assertLess(_position(UTIL, "Report the"), _position(UTIL, "Write the"))

    def test_the_read_and_the_write_hand_the_applier_the_same_payload(self):
        read = _task(UTIL, "Read the stored")
        write = _task(UTIL, "Write the")
        self.assertEqual(read["ansible.builtin.shell"], write["ansible.builtin.shell"])
        self.assertEqual(
            read["args"]["stdin"].replace("'mode': 'read'", "'mode': 'write'"),
            write["args"]["stdin"],
        )


if __name__ == "__main__":
    unittest.main()
