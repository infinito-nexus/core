"""The shared test runner mounts the passledger ledger and says when it lacks it."""

from __future__ import annotations

import unittest

from tests.integration.scripts.tests.code._wrapper_runner import WrapperRunner


class TestWrapperRunnerLedger(WrapperRunner, unittest.TestCase):
    def test_a_runner_started_with_the_ledger_off_still_mounts_the_ledger(
        self,
    ) -> None:
        ledger = self.base / "ledger"
        _, calls = self._test_run(self.primary)
        run = next(call for call in calls if call.startswith("docker run "))
        self.assertIn(f"-v {ledger}:{ledger} ", run)

    def test_a_running_runner_without_the_ledger_mount_says_every_test_runs(
        self,
    ) -> None:
        ledger = self.base / "ledger"
        ledger.mkdir(exist_ok=True)
        roots = f"{self.primary}:{self.worktrees}"
        without, _ = self._test_run(
            self.primary,
            INFINITO_TEST_LEDGER="true",
            STUB_RUNNER_STATE="true",
            STUB_RUNNER_ROOTS=roots,
        )
        mounted, _ = self._test_run(
            self.primary,
            INFINITO_TEST_LEDGER="true",
            STUB_RUNNER_STATE="true",
            STUB_RUNNER_ROOTS=roots,
            STUB_RUNNER_MOUNTS=str(ledger),
        )
        self.assertIn("so every test runs", without.stderr)
        self.assertNotIn("so every test runs", mounted.stderr)


if __name__ == "__main__":
    unittest.main()
