from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "roles.web-app-openbao.tests.unit.python.test_recovery_key_migration"
)
INIT_TASKS = _unit.INIT_TASKS
includes = _unit.includes
index_of = _unit.index_of
is_copy = _unit.is_copy
is_recovery = _unit.is_recovery


def copies_between_load_and_recovery(tasks: list[dict]) -> bool:
    """Args:
        tasks: top-level tasks of 01_init.yml.

    Returns:
        Whether the copy sits after the first store load and before the block
        that rebuilds the AppRole.
    """
    load = index_of(tasks, lambda task: includes(task, "01_load.yml"))
    return load < index_of(tasks, is_copy) < index_of(tasks, is_recovery)


class TestRecoveryKeyCopy(unittest.TestCase):
    def test_the_copy_runs_between_the_store_load_and_the_approle_rebuild(self):
        self.assertTrue(copies_between_load_and_recovery(INIT_TASKS))

    def test_a_copy_after_the_rebuild_is_caught(self):
        index = index_of(INIT_TASKS, is_copy)
        late = INIT_TASKS[:index] + INIT_TASKS[index + 1 :] + [INIT_TASKS[index]]
        self.assertFalse(copies_between_load_and_recovery(late))


if __name__ == "__main__":
    unittest.main()
