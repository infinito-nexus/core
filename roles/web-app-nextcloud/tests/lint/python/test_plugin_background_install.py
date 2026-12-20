from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "roles.web-app-nextcloud.tests.unit.python.test_plugin_background_install"
)
BACKGROUND = _unit.BACKGROUND
PLUGIN = _unit.PLUGIN
_task = _unit._task
_tasks = _unit._tasks


class TestOrder(unittest.TestCase):
    def test_the_background_job_follows_the_occ_delegation_of_the_plugin_stage(self):
        join = _task(PLUGIN, "Join the background installs")
        for task in [*_tasks(BACKGROUND), join]:
            with self.subTest(task=task["name"]):
                self.assertNotIn("delegate_to", task)


if __name__ == "__main__":
    unittest.main()
