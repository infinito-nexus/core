from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CORE_TASKS = PROJECT_ROOT / "roles/web-app-openwebui/tasks/00_core.yml"
GRANT_FILE = "agent_models.yml"
ADMIN_FILE = "utils/admin.yml"
MCP_FILE = "utils/mcp.yml"
API_KEY_ASSERT = "🛑 Refuse the grant steps while Open WebUI refuses API keys"


def task_including(name):
    """
    Args:
        name: a task file name the include of the wanted task contains.

    Returns:
        The only task of ``00_core.yml`` that includes it.
    """
    found = [
        task
        for task in load_yaml_any(str(CORE_TASKS)) or []
        if name in str(task.get("ansible.builtin.include_tasks", ""))
    ]
    if len(found) != 1:
        raise AssertionError(f"{CORE_TASKS}: {len(found)} matching tasks, expected 1")
    return found[0]


class TestTaskOrder(unittest.TestCase):
    def setUp(self):
        self.names = [task.get("name", "") for task in load_yaml_any(str(CORE_TASKS))]

    def test_the_refusal_comes_before_any_grant_step(self):
        grant = task_including(GRANT_FILE)["name"]
        self.assertLess(self.names.index(API_KEY_ASSERT), self.names.index(grant))

    def test_the_administrator_exists_before_every_grant_step(self):
        admin = task_including(ADMIN_FILE)["name"]
        for step in (GRANT_FILE, MCP_FILE):
            with self.subTest(step=step):
                later = task_including(step)["name"]
                self.assertLess(self.names.index(admin), self.names.index(later))


if __name__ == "__main__":
    unittest.main()
