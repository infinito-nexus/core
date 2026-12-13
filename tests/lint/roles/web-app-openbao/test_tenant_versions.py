from __future__ import annotations

import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
TASK_NAME = "Keep only the current version of every tenant secret"


def role_vars() -> dict[str, Any]:
    return load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))


def workspace_tasks() -> list[dict[str, Any]]:
    return load_yaml_any(str(ROLE_DIR / "tasks" / "07_workspaces.yml"))


def versions_task() -> dict[str, Any]:
    return next(task for task in workspace_tasks() if TASK_NAME in task["name"])


class TestTenantVersions(unittest.TestCase):
    def test_only_the_tenant_mount_drops_old_versions(self) -> None:
        self.assertNotIn("loop", versions_task())
        self.assertIn("OPENBAO_TENANT_MOUNT", versions_task()["ansible.builtin.shell"])

    def test_the_setting_follows_the_mount_creation(self) -> None:
        names = [task["name"] for task in workspace_tasks()]
        mounts = next(
            i for i, name in enumerate(names) if "KV v2 workspace mounts" in name
        )
        self.assertEqual(names[mounts + 1], versions_task()["name"])


if __name__ == "__main__":
    unittest.main()
