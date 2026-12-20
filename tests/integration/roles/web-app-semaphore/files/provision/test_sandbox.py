from __future__ import annotations

import contextlib
import datetime as dt
import importlib
import os
import signal
import socket
import threading
import unittest
import unittest.mock as mock

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.provision.test_sandbox"
)
_case = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.provision._tofu_case"
)
BURST_BOUND = _unit.BURST_BOUND
JOIN_SECONDS = _unit.JOIN_SECONDS
READY_BOUND = _case.READY_BOUND
TofuCase = _case.TofuCase
sandbox = _case.sandbox
BURST = 4


def expired(seconds):
    """Args:
        seconds: a bound of :func:`sandbox.opened`.

    Returns:
        Once a socket timeout of ``seconds``, the kind that bounds the open,
        fired on a connection no peer writes to, so at least that bound
        passed.
    """
    reader, writer = socket.socketpair()
    with reader, writer:
        reader.settimeout(seconds)
        with contextlib.suppress(TimeoutError):
            reader.recv(1)


def unacknowledged(send):
    """Args:
        send: :meth:`sandbox.Channel.send`.

    Returns:
        It planted as a spawner that never sends :data:`sandbox.QUEUED`.
    """

    def sending(channel, message, descriptors=()):
        if message != sandbox.QUEUED:
            send(channel, message, descriptors)

    return sending


class TestOpenBurst(unittest.TestCase):
    setUp = _unit.TestOpenBurst.setUp

    def burst(self, *plants):
        """Args:
            plants: patchers active for the burst, a spawner that sends no
                :data:`sandbox.QUEUED` for a control.

        Returns:
            ``(tasks, failures)`` of :data:`BURST` concurrent
            :func:`sandbox.opened` bounded by :data:`BURST_BOUND`, whose
            allocations wait on a walk for leftovers that returns only once
            every open reached its allocation and the bound passed twice
            over after that; each sandbox stays open until every one of them
            opened, so no two of them can take one uid in turn.
        """
        queued = threading.Barrier(BURST + 1)
        opened = threading.Barrier(BURST)
        allocate = self.fake.spawner.allocate
        leftovers = self.fake.privileges.leftovers
        tasks, failures = [], []

        def allocating():
            queued.wait(JOIN_SECONDS)
            return allocate()

        def walked(uid):
            self.released.wait(JOIN_SECONDS)
            return leftovers(uid)

        def opening():
            try:
                with sandbox.opened() as task:
                    tasks.append(task)
                    opened.wait(JOIN_SECONDS)
            except sandbox.SandboxError as failure:
                failures.append(str(failure))

        openers = [threading.Thread(target=opening, daemon=True) for _ in range(BURST)]
        with contextlib.ExitStack() as stack:
            for plant in (
                mock.patch.object(sandbox, "OPEN_SECONDS", BURST_BOUND),
                mock.patch.object(self.fake.spawner, "allocate", allocating),
                mock.patch.object(self.fake.privileges, "leftovers", walked),
                *plants,
            ):
                stack.enter_context(plant)
            for opener in openers:
                opener.start()
            queued.wait(JOIN_SECONDS)
            expired(2 * BURST_BOUND)
            self.released.set()
            for opener in openers:
                opener.join(JOIN_SECONDS)
        self.assertEqual([o for o in openers if o.is_alive()], [])
        return tasks, failures

    def test_a_burst_of_opens_outlasts_the_bound_while_it_waits_for_a_uid(self):
        tasks, failures = self.burst()
        self.assertEqual(failures, [])
        self.assertEqual(len(set(tasks)), BURST)

    def test_negative_control_without_the_ack_the_burst_fails_its_bound(self):
        plant = mock.patch.object(
            sandbox.Channel, "send", unacknowledged(sandbox.Channel.send)
        )
        tasks, failures = self.burst(plant)
        self.assertEqual(tasks, [])
        within = f"the spawner opened no sandbox within {BURST_BOUND} seconds"
        self.assertEqual(failures, [within] * BURST)


ENDINGS = (("return", False, 0), ("fail", False, 1), ("trap", True, 1))


class TestSandboxLifetime(TofuCase):
    def session_child(self, sigint, alarm=False):
        """Args:
            sigint: the SIGINT behaviour of the fake tofu.
            alarm: whether the run budget ends once tofu is ready.

        Returns:
            ``(exit code of the run, pid of the child the fake tofu started
            in a session of its own)``.
        """
        self.plugin = "session"
        if alarm:
            self.when(self.ready, self.send(signal.SIGALRM))
        code, _ = self.run_apply(sigint, dt.timedelta(seconds=READY_BOUND))
        return code, self.tofu_report()["plugin"]

    def assert_gone(self, pid):
        state = self.stat(pid)
        if state is not None and state[0] != "Z":
            os.kill(pid, signal.SIGKILL)
            self.fail(f"the child {pid} in a session of its own outlived its call")

    def test_no_process_of_a_sandbox_outlives_its_call(self):
        for sigint, alarm, expected in ENDINGS:
            with self.subTest(sigint=sigint):
                self.ready.unlink(missing_ok=True)
                self.helpers = []
                code, child = self.session_child(sigint, alarm=alarm)
                self.assertEqual(code, expected)
                self.assertNotEqual(child, 0)
                self.assert_gone(child)

    def test_the_task_directory_is_gone_after_the_run(self):
        code, child = self.session_child("return")
        self.assertEqual(code, 0)
        self.assertIsNotNone(self.task)
        self.assertFalse(self.task.exists())
        self.assertFalse(self.task.parent.exists())
        self.assertEqual(list((self.root / "sandboxes").iterdir()), [])
        self.assert_gone(child)


if __name__ == "__main__":
    unittest.main()
