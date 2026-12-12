from __future__ import annotations

import unittest
from typing import TYPE_CHECKING, Any

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

_TASKS = PROJECT_ROOT / "roles" / "sys-svc-container" / "tasks"
_GUARD = "🛑 Refuse a daemon key dockerd already gets as a flag"
_WRITE = "🔧 Configure the container daemon"


def _tasks(path: Path) -> list[dict[str, Any]]:
    """
    Args:
        path: a task file of the role.

    Returns:
        Its tasks.
    """
    return DataLoader().load_from_file(str(path)) or []


def _conditions(task: dict[str, Any]) -> list[str]:
    """
    Args:
        task: one task.

    Returns:
        Its ``when`` as a list.
    """
    when = task.get("when") or []
    return [when] if isinstance(when, str) else list(when)


class TestDaemonWriter(unittest.TestCase):
    def test_every_bare_host_runs_the_writer(self):
        includes = [
            task
            for task in _tasks(_TASKS / "00_core.yml")
            if task.get("include_tasks") == "daemon_config.yml"
        ]
        self.assertEqual(len(includes), 1)
        self.assertEqual(_conditions(includes[0]), ["not (DOCKER_IN_CONTAINER | bool)"])

    def test_the_guard_runs_before_the_write(self):
        names = [task.get("name") for task in _tasks(_TASKS / "daemon_config.yml")]
        self.assertLess(names.index(_GUARD), names.index(_WRITE))

    def test_an_unchanged_config_leaves_dockerd_alone(self):
        write = {
            task.get("name"): task for task in _tasks(_TASKS / "daemon_config.yml")
        }[_WRITE]
        self.assertEqual(
            _conditions(write),
            ["sys_svc_container_daemon_after != sys_svc_container_daemon_current"],
        )
        self.assertEqual(write.get("notify"), "container-manager-restart")


if __name__ == "__main__":
    unittest.main()
