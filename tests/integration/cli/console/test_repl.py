import importlib
import unittest

_unit = importlib.import_module("tests.unit.python.cli.console.test_repl")
_MainLoopHarness = _unit._MainLoopHarness


class TestLs(_MainLoopHarness, unittest.TestCase):
    def test_ls_does_not_dispatch_a_command(self):
        rc, calls, _, out = self._run_with_inputs(["ls", "exit"])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])
        self.assertIn("administration", out)


if __name__ == "__main__":
    unittest.main()
