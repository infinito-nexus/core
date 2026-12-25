from __future__ import annotations

import importlib
import os
import signal
import time
import unittest
import unittest.mock as mock
from pathlib import Path

_pure = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.provision._fake_provision"
)
_spawner = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.provision._fake_spawner"
)
FakeSpawner = _spawner.FakeSpawner
TempCase = _pure.TempCase
load = _pure.load

provision = load("provision")
CLEANUP_PAUSE = 0.5


class TestTaskDirectoryBudget(TempCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(signal.signal, signal.SIGALRM, signal.getsignal(signal.SIGALRM))
        self.addCleanup(signal.alarm, 0)
        patcher = mock.patch.object(provision.tempfile, "tempdir", str(self.root))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.spawner = FakeSpawner(
            load("sandbox.spawner"),
            self.root / "sandboxes",
            self.root,
            Path(os.devnull),
            provision.OPENTOFU / "tofurc",
        )
        self.addCleanup(self.spawner.close)

    def purging(self, before):
        """Args:
        before: called in the spawner right before it removes the files of
            a sandbox.
        """
        purge = self.spawner.privileges.purge

        def purged(*arguments):
            before()
            purge(*arguments)

        patcher = mock.patch.object(self.spawner.privileges, "purge", purged)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_budget_end_during_the_cleanup_fires_once_it_removed_the_task(self):
        def over(*_):
            raise provision.opentofu.BudgetError("over budget")

        signal.signal(signal.SIGALRM, over)
        self.purging(lambda: time.sleep(CLEANUP_PAUSE))
        with (
            self.assertRaisesRegex(provision.opentofu.BudgetError, "over budget"),
            provision.task_directory() as task,
        ):
            signal.setitimer(signal.ITIMER_REAL, CLEANUP_PAUSE / 2)
        self.assertFalse(task.exists())

    def test_the_task_directory_defers_the_budget_during_its_cleanup(self):
        signal.signal(signal.SIGALRM, lambda *_: None)
        armed = []
        self.purging(lambda: armed.append(signal.getitimer(signal.ITIMER_REAL)[0]))
        with provision.task_directory() as task:
            signal.alarm(100)
        self.assertEqual(armed, [0.0])
        self.assertFalse(task.exists())
        self.assertGreater(signal.getitimer(signal.ITIMER_REAL)[0], 90)

    def test_the_task_directory_is_removed_after_a_failure(self):
        with self.assertRaises(RuntimeError), provision.task_directory() as task:
            (task / "backend.tfbackend").write_text("x")
            raise RuntimeError("tofu failed")
        self.assertFalse(task.exists())
        self.assertFalse(task.parent.exists())


if __name__ == "__main__":
    unittest.main()
