from __future__ import annotations

import importlib
import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-espocrm.test_cache_rebuild_order"
)
ROLE = _unit.ROLE
HOOK_CLASS_ENV = _unit.HOOK_CLASS_ENV
ESPO_REBUILD = _unit.ESPO_REBUILD
_cmd = _unit._cmd
_index = _unit._index
_live = _unit._live
_modules = _unit._modules
_synced = _unit._synced
_violations = _unit._violations


class TestCacheRebuildOrder(unittest.TestCase):
    def test_the_cache_is_rebuilt_once_after_every_module_sync_and_then_asserted(self):
        self.assertTrue(_modules())
        self.assertEqual([], _violations(_live()))

    def test_a_module_synced_after_the_rebuild_is_caught(self):
        tasks = _live()
        variables = load_yaml_any(
            str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={}
        )
        sync = tasks.pop(_index(tasks, lambda task: _synced(task, variables)))
        tasks.append(sync)
        problems = _violations(tasks)
        self.assertIn(
            f"{sync['name']} syncs a module after the cache rebuild", problems
        )
        self.assertTrue(
            any("never synced before the cache rebuild" in line for line in problems)
        )

    def test_an_assertion_before_the_rebuild_is_caught(self):
        tasks = _live()
        check = tasks.pop(
            _index(tasks, lambda task: HOOK_CLASS_ENV in task.get("environment", {}))
        )
        tasks.insert(_index(tasks, lambda task: ESPO_REBUILD.search(_cmd(task))), check)
        self.assertIn(
            "the sign-in hook is asserted before the cache rebuild", _violations(tasks)
        )

    def test_a_second_rebuild_is_caught(self):
        tasks = _live()
        rebuild = tasks[_index(tasks, lambda task: ESPO_REBUILD.search(_cmd(task)))]
        self.assertIn(
            "the EspoCRM cache is rebuilt 2 times instead of once",
            _violations([rebuild, *tasks]),
        )


if __name__ == "__main__":
    unittest.main()
