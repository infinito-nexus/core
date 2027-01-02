from __future__ import annotations

import fcntl
import importlib
import os
import subprocess
import sys
import threading
import time
import unittest

from utils.cache.files import PROJECT_ROOT

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.release.test_host_monitoring"
)
DIGEST = _unit.DIGEST
OTHER_LINE = _unit.OTHER_LINE
OWN_LINE = _unit.OWN_LINE
load = _unit.load

DIGEST_HELPER = (
    PROJECT_ROOT / "roles/svc-net-platform-monitoring/files/python/digest_line.py"
)
HELD_S = 1


class ReleaseHostMonitoringTests(unittest.TestCase):
    setUp = _unit.ReleaseHostMonitoringTests.setUp
    host_path = _unit.ReleaseHostMonitoringTests.host_path
    write_keys = _unit.ReleaseHostMonitoringTests.write_keys

    def test_a_deploy_edit_waits_for_the_release_lock(self):
        held = self.host_path(DIGEST)
        helper = DIGEST_HELPER
        self.assertEqual(self.mod.DIGEST_LOCK, load(helper, "digest_line").LOCK_SUFFIX)
        monitoring = self.mod.Monitoring(self.root, [DIGEST])
        with self.mod.digest_lock(held):
            deploy = subprocess.Popen(
                [sys.executable, str(helper), str(held), "worker", OTHER_LINE.strip()],
                stdout=subprocess.PIPE,
                text=True,
            )
            time.sleep(0.5)
            self.assertIsNone(deploy.poll())
            waiting = held.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
            self.assertEqual(waiting, OWN_LINE)
        self.assertEqual(deploy.communicate(timeout=30)[0], "changed\n")
        edited = held.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        self.assertEqual(edited, OWN_LINE + OTHER_LINE)
        lock = os.open(f"{held}{self.mod.DIGEST_LOCK}", os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        holder = threading.Timer(HELD_S, os.close, [lock])
        holder.start()
        self.addCleanup(holder.join)
        started = time.monotonic()
        self.assertEqual(monitoring.remove()["federation_token"], 1)
        self.assertGreaterEqual(time.monotonic() - started, HELD_S / 2)
        self.assertFalse(held.exists())


if __name__ == "__main__":
    unittest.main()
