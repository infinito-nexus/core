from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module("tests.unit.python.tasks.utils.rbac.test_sync_callers")
COLLECT = _unit.COLLECT
READERS = _unit.READERS
SYNC = _unit.SYNC
_chains = _unit._chains
_params = _unit._params
_roots = _unit._roots
_scope = _unit._scope


class TestEveryIncludeOfTheMemberUtilsPassesItsParameters(unittest.TestCase):
    def test_every_include_passes_every_parameter_of_its_util(self) -> None:
        roots = _roots()
        self.assertTrue(roots)
        for util in (SYNC, COLLECT, *READERS):
            self.assertTrue(_params(util), util)
        for path, includes in roots.items():
            for task, target in includes:
                for via, _, _, missing in _chains(target, _scope(task), (path, target)):
                    with self.subTest(chain=" -> ".join(via)):
                        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
