from __future__ import annotations

import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"


def apply_tasks() -> list[dict[str, Any]]:
    return load_yaml_any(str(ROLE_DIR / "tasks/workspace/apply.yml"))


class TestTheSnapshotFollowsTheKey(unittest.TestCase):
    def test_the_prune_guard_runs_before_the_backup_block(self) -> None:
        tasks = apply_tasks()
        guard = next(
            task
            for task in tasks
            if "OPENBAO_RAFT_SNAPSHOT_KEEP" in str(task.get("ansible.builtin.assert"))
        )
        backup = next(task for task in tasks if "block" in task)
        self.assertLess(tasks.index(guard), tasks.index(backup))


if __name__ == "__main__":
    unittest.main()
