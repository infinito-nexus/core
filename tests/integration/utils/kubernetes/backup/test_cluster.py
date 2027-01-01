# covers: utils/kubernetes/backup/cluster.py utils/kubernetes/backup/programs.py roles/svc-bkp-kubernetes-2-local/files/shell/pod/** tests/integration/utils/kubernetes/backup/_exec.py
from __future__ import annotations

import filecmp
import hashlib
import os
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
from pathlib import Path

from utils import PROJECT_ROOT
from utils.kubernetes.backup import cluster as module
from utils.kubernetes.backup.cluster import Cluster, Pod
from utils.kubernetes.backup.errors import BackupError


class TestPush(unittest.TestCase):
    SQL = b"SELECT 1;\n" * 100_000

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.file = self.folder / "restore_new.sql"
        self.sent = self.folder / "sent.sql"
        self.sent.write_bytes(self.SQL)
        for name in ("ASK_SECONDS", "POLL_SECONDS"):
            changed = mock.patch.object(module, name, 0.2)
            changed.start()
            self.addCleanup(changed.stop)

    def push(self, way: str, digest: str, seconds: int = 30) -> str:
        """
        Args:
            way: what the caller hears, see ``_exec.py``.
            digest: the checksum the program is told.
            seconds: how long it may run.
        """
        script = str(Path(__file__).with_name("_exec.py"))
        command = [sys.executable, script, way, str(self.folder)]
        pod = Pod("role", "database-0", "database", "bash")
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(PROJECT_ROOT)}):
            return Cluster(command, 5, seconds).push(
                pod, "replay/mariadb.sh", digest, str(self.file), source=[self.SQL]
            )

    def test_the_result_is_that_of_the_program_whatever_the_connection_does(
        self,
    ) -> None:
        right = hashlib.sha256(self.SQL).hexdigest()
        for way in ("told", "lost", "unnoticed", "never", "late"):
            with self.subTest(way=way):
                self.file.unlink(missing_ok=True)
                began = time.monotonic()
                self.assertEqual("", self.push(way, right))
                self.assertTrue(filecmp.cmp(self.sent, self.file, shallow=False))
                self.assertLess(time.monotonic() - began, 20)
                with self.assertRaisesRegex(BackupError, "1: the SQL did not arrive"):
                    self.push(way, "another")
                self.assertFalse(self.file.exists())

    def test_a_result_nobody_tells_is_no_success(self) -> None:
        right = hashlib.sha256(self.SQL).hexdigest()
        for way, said in (
            ("silent", "Unable to connect"),
            ("empty", "empty answer"),
            ("vanished", "ended without a result"),
        ):
            with self.subTest(way=way), self.assertRaisesRegex(BackupError, said):
                self.push(way, right)

    def test_a_program_that_never_ends_is_given_up(self) -> None:
        errors: list[BackupError] = []

        def push() -> None:
            try:
                self.push("stuck", "any", seconds=2)
            except BackupError as error:
                errors.append(error)

        waiting = threading.Thread(target=push, daemon=True)
        waiting.start()
        waiting.join(20)
        self.assertFalse(waiting.is_alive())
        self.assertRegex(str(errors), "mariadb.sh did not end in 2 seconds")


if __name__ == "__main__":
    unittest.main()
