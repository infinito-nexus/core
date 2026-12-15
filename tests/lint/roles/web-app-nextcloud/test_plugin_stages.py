from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

STAGES = PROJECT_ROOT / "roles/web-app-nextcloud/tasks/02_manager_ops/06_plugin"
INSTALL = STAGES / "02_install.yml"
ENABLE = STAGES / "03_enable.yml"


def _tasks(path) -> list[dict]:
    return load_yaml_any(str(path), default_if_missing=[])


def _queue(path) -> dict:
    return next(task for task in _tasks(path) if "Queue" in task.get("name", ""))


class TestEnableStageAfterInstall(unittest.TestCase):
    def setUp(self):
        tasks = _tasks(INSTALL)
        self.enable_index = next(
            i
            for i, task in enumerate(tasks)
            if task.get("include_tasks") == "03_enable.yml"
        )
        self.queue_index = next(
            i for i, task in enumerate(tasks) if "Queue" in task.get("name", "")
        )
        self.queue = tasks[self.queue_index]

    def test_the_direct_queue_appends_like_the_enable_stage(self):
        self.assertEqual(
            self.queue["ansible.builtin.set_fact"],
            _queue(ENABLE)["ansible.builtin.set_fact"],
        )

    def test_the_queue_keeps_the_install_loop_order(self):
        self.assertEqual(self.queue_index, self.enable_index + 1)


if __name__ == "__main__":
    unittest.main()
