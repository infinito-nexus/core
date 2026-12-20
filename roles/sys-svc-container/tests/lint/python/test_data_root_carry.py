from __future__ import annotations

import importlib
import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT, iter_project_files

_unit = importlib.import_module(
    "roles.sys-svc-container.tests.unit.python.test_data_root_carry"
)
_TASKS = _unit._TASKS
_VARIABLE = _unit._VARIABLE
_tasks = _unit._tasks

_WRITER = PROJECT_ROOT / "roles" / "sys-svc-container" / "tasks" / "daemon_config.yml"
_READ = "🔎 Read the docker daemon config already on this host"
_CARRY = "📦 Carry a data-root someone else already set"
_RENDER = "🧩 Render the container daemon config"


def _setters(path: Path) -> list[str]:
    """
    Args:
        path: a task file of the role.

    Returns:
        The names of its tasks that set the data-root fact.
    """
    return [
        task.get("name", "")
        for task in _tasks(path)
        if _VARIABLE in (task.get("ansible.builtin.set_fact") or {})
    ]


class TestDataRootCarry(unittest.TestCase):
    def test_only_the_writer_sets_the_data_root(self) -> None:
        paths = sorted(
            path
            for path in map(Path, iter_project_files(extensions=(".yml",)))
            if path.is_relative_to(_TASKS)
        )
        setters = {
            path.relative_to(_TASKS).as_posix(): _setters(path)
            for path in paths
            if _setters(path)
        }
        self.assertEqual(set(setters), {"daemon_config.yml"})

    def test_the_writer_reads_the_data_root_before_it_renders(self) -> None:
        tasks = DataLoader().load_from_file(str(_WRITER), trusted_as_template=True)
        names = [task.get("name", "") for task in tasks or []]
        self.assertLess(names.index(_READ), names.index(_CARRY))
        self.assertLess(
            names.index(_CARRY),
            names.index(_RENDER),
            "daemon.json.j2 reads the data-root, so every path that includes "
            "daemon_config.yml, bare kata and agent-broker hosts too, must set it first",
        )


if __name__ == "__main__":
    unittest.main()
