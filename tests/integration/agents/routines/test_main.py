from __future__ import annotations

import contextlib
import io
import os
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path

from agents.routines.__main__ import LOG_FAILED_EXIT, supervise
from tests.unit.python.agents.routines import written_text

_FAMILY = """
import os, subprocess, sys, time
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(sys.argv[1], "w") as handle:
    handle.write(f"{os.getpid()} {grandchild.pid}")
print("started", flush=True)
time.sleep(5)
"""


def _alive(pid: int) -> bool:
    try:
        with Path(f"/proc/{pid}/stat").open(encoding="utf-8") as handle:
            stat = handle.read()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


class TestLogWrite(unittest.TestCase):
    def test_a_failed_log_write_aborts_and_leaves_no_child(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pids = Path(tmp) / "pids"
            with contextlib.redirect_stderr(io.StringIO()) as err:
                code = supervise(
                    [sys.executable, "-c", _FAMILY, str(pids)], Path("/dev/full")
                )
            family = [int(pid) for pid in written_text(pids).split()]
        try:
            self.assertEqual(code, LOG_FAILED_EXIT)
            self.assertIn("/dev/full", err.getvalue())
            deadline = time.monotonic() + 5
            while any(_alive(pid) for pid in family) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual([pid for pid in family if _alive(pid)], [])
        finally:
            for pid in family:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)

    def test_the_output_reaches_the_log_and_the_status_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "run.log"
            with contextlib.redirect_stdout(io.StringIO()):
                code = supervise(
                    [sys.executable, "-c", "print('hello'); raise SystemExit(5)"], log
                )
            self.assertEqual(code, 5)
            self.assertEqual(written_text(log), "hello\n")


if __name__ == "__main__":
    unittest.main()
