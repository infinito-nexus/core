from __future__ import annotations

import datetime as dt
import importlib
import os
import signal
import subprocess
import sys
import time
import unittest
import unittest.mock as mock
from pathlib import Path

_case = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.provision._tofu_case"
)
READY_BOUND = _case.READY_BOUND
READY_POLL = _case.READY_POLL
RUNNER = _case.RUNNER
TEST_BUDGET = _case.TEST_BUDGET
TofuCase = _case.TofuCase
provision = _case.provision
sandbox = _case.sandbox


class TestTofuBudget(TofuCase, unittest.TestCase):
    def test_a_budget_end_interrupts_tofu_which_releases_its_lock(self):
        self.when(self.ready, self.send(signal.SIGALRM))
        code, stderr = self.run_apply("trap", dt.timedelta(seconds=READY_BOUND))
        self.assertEqual(code, 1)
        self.assertTrue(self.sigint.is_file())
        self.assertFalse(self.lock.exists())
        self.assertIn(f"the run exceeded its time budget of {TEST_BUDGET}", stderr)
        self.assertIn("tofu apply stopped on SIGINT with exit code 130", stderr)
        self.assert_tofu_ended()

    def test_tofu_leads_a_session_of_its_own(self):
        self.when(self.ready, self.send(signal.SIGALRM))
        self.run_apply("trap", dt.timedelta(seconds=READY_BOUND))
        report = self.tofu_report()
        self.assertEqual(report["group"], report["pid"])
        self.assertNotEqual(report["group"], os.getpgrp())

    def test_the_kill_after_the_grace_takes_the_plugins_of_tofu(self):
        self.plugin = "spawn"
        self.when(self.ready, self.send(signal.SIGALRM))
        code, stderr = self.run_apply("ignore", dt.timedelta(milliseconds=200))
        self.assert_ended(self.tofu_report()["plugin"], "the plugin of tofu")
        self.assertEqual(code, 1)
        self.assertIn("ignored SIGINT", stderr)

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

    def test_a_plugin_outliving_tofu_ends_with_the_run(self):
        self.plugin = "spawn"
        self.when(self.ready, self.send(signal.SIGALRM))
        code, stderr = self.run_apply("trap", dt.timedelta(seconds=READY_BOUND))
        self.assertEqual(code, 1)
        self.assertIn("tofu apply stopped on SIGINT with exit code 130", stderr)
        self.assert_ended(self.tofu_report()["plugin"], "the plugin of tofu")

    def kill_tofu(self):
        os.kill(self.tofu_report()["pid"], signal.SIGKILL)

    def test_a_tofu_killed_by_a_signal_fails_the_run_with_its_plugins(self):
        self.plugin = "spawn"
        self.when(self.ready, self.kill_tofu)
        code, stderr = self.run_apply("trap", dt.timedelta(seconds=1))
        self.assertEqual(code, 1)
        self.assertIn(f"tofu apply was killed by signal {int(signal.SIGKILL)}", stderr)
        self.assertIn("may miss resources and keep its lock", stderr)
        report = self.tofu_report()
        self.assert_ended(report["plugin"], "the plugin of tofu")
        self.assert_ended(report["pid"], "the fake tofu")

    def test_negative_control_tofu_ignoring_sigint_is_killed_after_the_grace(self):
        grace = dt.timedelta(milliseconds=200)
        self.when(self.ready, self.send(signal.SIGALRM))
        code, stderr = self.run_apply("ignore", grace)
        self.assertEqual(code, 1)
        self.assertFalse(self.sigint.exists())
        self.assertTrue(self.lock.is_file())
        self.assertIn(f"the run exceeded its time budget of {TEST_BUDGET}", stderr)
        self.assertIn(f"tofu apply ignored SIGINT for {grace} and was killed", stderr)
        self.assert_tofu_ended()

    def test_a_sigterm_interrupts_tofu_which_releases_its_lock(self):
        self.when(self.ready, self.send(signal.SIGTERM))
        code, _ = self.run_apply("trap", dt.timedelta(seconds=READY_BOUND))
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertTrue(self.sigint.is_file())
        self.assertFalse(self.lock.exists())
        self.assert_tofu_ended()

    def on_run_request(self, action):
        """Args:
            action: called with a ``deliver`` callable that sends the request
                to run ``tofu``, in place of :meth:`sandbox.Channel.send` for
                that request; every other message goes out as it is.

        Returns:
            The ops of every message sent from here on, in order.
        """
        send = sandbox.Channel.send
        ops = []

        def sent(channel, message, descriptors=()):
            ops.append(message.get("op"))
            if message.get("op") != "run":
                return send(channel, message, descriptors)
            return action(lambda: send(channel, message, descriptors))

        self.patched(sandbox.Channel, "send", sent)
        return ops

    def on_start(self, action):
        """Args:
        action: called with a ``deliver`` callable that runs
            :meth:`sandbox.Sandbox.start`, in place of it.
        """
        start = sandbox.Sandbox.start

        def started(box, *arguments):
            return action(lambda: start(box, *arguments))

        self.patched(sandbox.Sandbox, "start", started)

    def patched(self, owner, name, replacement):
        patcher = mock.patch.object(owner, name, replacement)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stopped_at(self, hook, *signums):
        """Args:
            hook: :meth:`on_run_request` or :meth:`on_start`.
            signums: the signals this process sends itself, in turn, once the
                hooked call delivered and the fake tofu got ready, before that
                call returns.

        Returns:
            :meth:`run_apply` of a fake tofu that traps SIGINT.
        """

        def action(deliver):
            deliver()
            self.assertTrue(self.appeared(self.ready), "the fake tofu never got ready")
            for signum in signums:
                os.kill(os.getpid(), signum)

        hook(action)
        return self.run_apply("trap", dt.timedelta(seconds=READY_BOUND))

    def assert_released(self):
        self.assertTrue(self.sigint.is_file())
        self.assertFalse(self.lock.exists())
        self.assert_tofu_ended()

    def test_a_sigterm_inside_the_run_request_interrupts_tofu(self):
        code, _ = self.stopped_at(self.on_run_request, signal.SIGTERM)
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assert_released()

    def test_a_sigterm_right_after_the_start_interrupts_tofu(self):
        code, _ = self.stopped_at(self.on_start, signal.SIGTERM)
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assert_released()

    def test_a_budget_end_inside_the_run_request_interrupts_tofu(self):
        code, stderr = self.stopped_at(self.on_run_request, signal.SIGALRM)
        self.assertEqual(code, 1)
        self.assertIn("tofu apply stopped on SIGINT with exit code 130", stderr)
        self.assert_released()

    def test_a_budget_end_right_after_the_start_interrupts_tofu(self):
        code, stderr = self.stopped_at(self.on_start, signal.SIGALRM)
        self.assertEqual(code, 1)
        self.assertIn("tofu apply stopped on SIGINT with exit code 130", stderr)
        self.assert_released()

    def test_two_signals_inside_the_run_request_reach_both_handlers(self):
        ran = []
        for name in ("_terminate", "_over_budget"):
            handler = getattr(provision, name)
            self.patched(provision, name, self.recording(handler, ran))
        code, stderr = self.stopped_at(
            self.on_run_request, signal.SIGTERM, signal.SIGALRM
        )
        self.assertEqual(ran, [signal.SIGTERM, signal.SIGALRM])
        self.assertEqual(code, 1)
        self.assertIn("tofu apply stopped on SIGINT with exit code 130", stderr)
        self.assert_released()

    @staticmethod
    def recording(handler, ran):
        """Args:
            handler: a signal handler.
            ran: the list each call appends its signal to before ``handler``
                runs.

        Returns:
            The recording handler.
        """

        def recorded(signum, frame):
            ran.append(signum)
            handler(signum, frame)

        return recorded

    def test_a_sigterm_in_a_failed_run_request_signals_no_run(self):
        def refused(_deliver):
            os.kill(os.getpid(), signal.SIGTERM)
            raise BrokenPipeError

        ops = self.on_run_request(refused)
        started = time.monotonic()
        code, _ = self.run_apply("trap", dt.timedelta(seconds=READY_BOUND))
        self.assertLess(time.monotonic() - started, READY_BOUND)
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertNotIn("signal", ops)
        self.assertFalse(self.ready.exists())

    def test_negative_control_a_sigterm_kills_tofu_ignoring_sigint_after_the_grace(
        self,
    ):
        grace = dt.timedelta(milliseconds=200)
        self.when(self.ready, self.send(signal.SIGTERM))
        code, _ = self.run_apply("ignore", grace)
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertFalse(self.sigint.exists())
        self.assertTrue(self.lock.is_file())
        self.assert_tofu_ended()

    def test_a_second_signal_in_the_grace_kills_tofu_at_once(self):
        self.when(self.ready, self.send(signal.SIGALRM))
        self.when(self.sigint, self.send(signal.SIGTERM))
        started = time.monotonic()
        code, _ = self.run_apply("linger", dt.timedelta(seconds=READY_BOUND))
        self.assertLess(time.monotonic() - started, READY_BOUND)
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertTrue(self.lock.is_file())
        self.assert_tofu_ended()

    def test_a_stop_holds_the_budget_off_during_the_grace(self):
        armed = []
        self.when(self.ready, self.send(signal.SIGTERM))
        self.when(
            self.sigint,
            lambda: armed.append(signal.getitimer(signal.ITIMER_REAL)[0]),
        )
        code, _ = self.run_apply("linger", dt.timedelta(seconds=1))
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertEqual(armed, [0.0])
        self.assert_tofu_ended()


if __name__ == "__main__":
    unittest.main()
