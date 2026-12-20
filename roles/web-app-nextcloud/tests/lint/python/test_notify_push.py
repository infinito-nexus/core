from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "roles.web-app-nextcloud.tests.unit.python.test_notify_push"
)
TASKS_FILE = _unit.TASKS_FILE


class TestNotifyPushWebsocketTaskWiring(unittest.TestCase):
    def test_patch_then_fail_closed_probe_follow_the_setup(self):
        tasks = load_yaml_any(str(TASKS_FILE))
        programs = {
            re.search(
                r"'(php/addons/notify_push/[a-z_/]+\.php)'",
                task["ansible.builtin.command"]["stdin"],
            ).group(1): index
            for index, task in enumerate(tasks)
            if "stdin" in task.get("ansible.builtin.command", {})
        }
        setup = next(
            i for i, task in enumerate(tasks) if "notify_push:setup" in str(task)
        )
        patch = programs["php/addons/notify_push/websocket/patch.php"]
        probe = programs["php/addons/notify_push/websocket/probe.php"]
        self.assertLess(setup, patch)
        self.assertLess(patch, probe)


if __name__ == "__main__":
    unittest.main()
