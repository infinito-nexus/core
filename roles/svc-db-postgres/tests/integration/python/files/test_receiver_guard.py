# covers: roles/svc-db-postgres/files/shell/receiver_guard.sh roles/svc-db-postgres/files/shell/end_receiver.sh
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

ROLE = "roles/svc-db-postgres/files"
SCRIPT = PROJECT_ROOT / ROLE / "shell/receiver_guard.sh"
PROGRAM = PROJECT_ROOT / ROLE / "shell/end_receiver.sh"
PSQL = Path(__file__).parent / "fixtures/psql/refuses.sh"


def _runs_on(process: subprocess.Popen[bytes]) -> bool:
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        return True
    return False


class TestReceiverGuard(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        shutil.copy(PSQL, self.folder / "psql")
        (self.folder / "psql").chmod(0o700)
        self.calls = self.folder / "calls"

    def _start(self, interval: str) -> subprocess.Popen[bytes]:
        guard = subprocess.Popen(
            ["/bin/sh", str(SCRIPT)],
            env={
                "PATH": f"{self.folder}:/usr/bin:/bin",
                "CALLS": str(self.calls),
                "CONNECT_SECONDS": "5",
                "INTERVAL_SECONDS": interval,
                "STATEMENT_FILE": "/guard/end.sql",
                "PROGRAM_FILE": str(PROGRAM),
            },
        )
        self.addCleanup(guard.wait)
        self.addCleanup(guard.kill)
        return guard

    def _seen(self, number: int) -> list[str]:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.calls.exists():
                lines = self.calls.read_text().splitlines()  # nocheck: cache-read  log
                if len(lines) >= number:
                    return lines
            time.sleep(0.02)
        raise AssertionError(f"psql ran less than {number} times")

    def test_it_goes_on_while_the_instance_does_not_answer(self) -> None:
        guard = self._start("0.05")
        first, *_ = self._seen(3)
        self.assertIsNone(guard.poll())
        self.assertIn("--set=connect_seconds=5", first)
        self.assertIn("--file=/guard/end.sql", first)

    def test_the_server_gets_the_program_that_ends_a_receiver(self) -> None:
        self._start("60")
        self.assertIn("xargs", "\n".join(self._seen(1)))
        for stays in (False, True):
            with self.subTest(stays=stays):
                receiver = subprocess.Popen(["sleep", "60"])
                self.addCleanup(receiver.wait)
                self.addCleanup(receiver.kill)
                given = b"" if stays else f"{receiver.pid}\n".encode()
                done = subprocess.run(["sh", str(PROGRAM)], input=given, check=False)
                self.assertEqual(0, done.returncode)
                self.assertEqual(stays, _runs_on(receiver))

    def test_it_ends_at_once_when_the_pod_ends(self) -> None:
        guard = self._start("60")
        self._seen(1)
        guard.terminate()
        self.assertEqual(0, guard.wait(timeout=5))


if __name__ == "__main__":
    unittest.main()
