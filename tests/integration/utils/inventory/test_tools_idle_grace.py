from __future__ import annotations

import importlib
import sys
import unittest

from utils.inventory import tools_idle

_unit = importlib.import_module(
    "tests.unit.python.utils.inventory.test_tools_idle_grace"
)

GRACE = _unit.GRACE
_Stamps = _unit._Stamps


class TestMain(_Stamps, unittest.TestCase):
    _main = _unit.TestMain._main
    _stop_command = _unit.TestMain._stop_command

    def _probe(self) -> list[str]:
        script = (
            "import pathlib, sys; "
            f"sys.exit(0 if list(pathlib.Path({str(self.stamps)!r}).glob("
            f"{tools_idle.RUN_PREFIX + '*'!r})) else 7)"
        )
        return [sys.executable, "-c", script]

    def test_run_holds_a_stamped_run_while_the_command_runs(self) -> None:
        self.assertEqual(self._main("run", "--", *self._probe()), 0)
        self.assertFalse(tools_idle.running(self.stamps))
        self.assertTrue((self.stamps / tools_idle.LAST).is_file())

    def test_run_passes_the_command_status_through(self) -> None:
        failing = [sys.executable, "-c", "raise SystemExit(3)"]
        self.assertEqual(self._main("run", "--", *failing), 3)

    def test_stop_if_idle_runs_the_stop_once_the_grace_passed(self) -> None:
        self._finished_run(GRACE + 1)
        command, flag = self._stop_command()
        self.assertEqual(self._main("stop-if-idle", "--", *command), 0)
        self.assertTrue(flag.exists())


if __name__ == "__main__":
    unittest.main()
