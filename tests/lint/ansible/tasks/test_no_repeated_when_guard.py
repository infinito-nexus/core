"""Lint: tasks that share a condition sit in one block guarded once.

Two neighbouring tasks with the same ``when`` repeat a guard that a block
states once, as ``sys-svc-wazuh-agent``'s ``tasks/main.yml`` does. Every task
file in every role is checked, blocks, rescues and always sections included.
"""

from __future__ import annotations

import unittest

from utils.cache import ROLES_DIR
from utils.cache.yaml import load_yaml_any


def _condition(task):
    when = task.get("when")
    if when is None:
        return None
    return tuple(when) if isinstance(when, list) else (when,)


def _repeats(tasks, where, found):
    if not isinstance(tasks, list):
        return
    previous = None
    for task in tasks:
        if not isinstance(task, dict):
            previous = None
            continue
        condition = _condition(task)
        if condition and condition == previous:
            found.append(
                f"{where}: {task.get('name', '<unnamed>')} repeats the guard {list(condition)}"
            )
        previous = condition
        for section in ("block", "rescue", "always"):
            _repeats(task.get(section), where, found)


class TestNoRepeatedWhenGuard(unittest.TestCase):
    def test_no_two_neighbouring_tasks_repeat_a_guard(self):
        found: list[str] = []
        root = ROLES_DIR.parent
        for path in sorted(ROLES_DIR.glob("*/tasks/**/*.yml")):
            _repeats(
                load_yaml_any(str(path), default_if_missing=[]),
                path.relative_to(root),
                found,
            )
        self.assertEqual(
            found, [], "wrap the tasks in one block that states the condition once"
        )


if __name__ == "__main__":
    unittest.main()
