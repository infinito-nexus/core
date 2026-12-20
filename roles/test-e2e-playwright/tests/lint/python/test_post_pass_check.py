from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module("roles.test-e2e-playwright.tests.unit.python")
role_task = _unit.role_task

TIMED_RUN = ("03_run_pass.yml", "🎬 Time and run the Playwright container")
CLOCK = "⏱️ Read the stack host clock the pass starts on"
RUN = "▶️ Run Playwright container"


class TestPostPassCheck(unittest.TestCase):
    def test_the_clock_is_read_on_the_stack_host_right_before_the_run(self) -> None:
        timed = role_task(*TIMED_RUN)
        names = [task["name"] for task in timed["block"]]
        self.assertEqual(names.index(CLOCK) + 1, names.index(RUN))


if __name__ == "__main__":
    unittest.main()
