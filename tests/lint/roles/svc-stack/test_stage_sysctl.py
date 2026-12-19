from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

STAGE = "tasks/utils/stack/stage.yml"
SYSCTL = "sys-sysctl"
RENDER = "roles/sys-svc-compose/tasks/utils/render_replicated_templates.yml"
STAGED = {
    "web-app-magento": ("tasks/00_core.yml", (RENDER,)),
    "web-app-shopware": (ROLE_FILE_TASKS_MAIN, ()),
}


def _flat(tasks: list) -> list[dict]:
    found = []
    for task in tasks or []:
        if isinstance(task, dict):
            found.append(task)
            found.extend(_flat(task.get("block")))
    return found


def _tasks(role: str, rel: str) -> list[dict]:
    path = PROJECT_ROOT / "roles" / role / rel
    return _flat(load_yaml_any(str(path), default_if_missing=[]))


def _sysctl_tasks(role: str, rel: str) -> list[dict]:
    return [
        task
        for task in _tasks(role, rel)
        if (task.get("ansible.builtin.include_role") or {}).get("name") == SYSCTL
    ]


class TestStageSysctl(unittest.TestCase):
    def test_each_role_raises_its_sysctl_before_its_bridged_backend(self) -> None:
        for role, (core, _renders) in STAGED.items():
            with self.subTest(role=role):
                self.assertEqual(_sysctl_tasks(role, core), [])
                self.assertEqual(_tasks(role, STAGE)[0], _sysctl_tasks(role, STAGE)[0])


if __name__ == "__main__":
    unittest.main()
