from __future__ import annotations

import importlib
import subprocess
import sys
import time
import unittest
from pathlib import Path

_case = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.provision._tofu_case"
)
READY_BOUND = _case.READY_BOUND
READY_POLL = _case.READY_POLL
RUNNER = _case.RUNNER
TofuCase = _case.TofuCase
provision = _case.provision


class TestTofuBudget(TofuCase, unittest.TestCase):
    def test_the_death_of_the_runner_takes_tofu_and_its_plugins(self):
        self.plugin = "spawn"
        runner = subprocess.Popen(
            [sys.executable, "-c", RUNNER, str(Path(provision.__file__).parent)],
            env=self.environment("trap") | {"TMPDIR": str(self.root)},
        )
        self.addCleanup(runner.wait)
        deadline = time.monotonic() + READY_BOUND
        while not self.ready.exists() and time.monotonic() < deadline:
            time.sleep(READY_POLL)
        runner.kill()
        self.assertTrue(self.ready.exists(), "the fake tofu never got ready")
        report = self.tofu_report()
        self.assert_ended(report["plugin"], "the plugin of tofu")
        self.assert_ended(report["pid"], "the fake tofu")


if __name__ == "__main__":
    unittest.main()
