from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.runner import jobs

NOW = 1_800_000_000.0
STRAY_ID = "000000000000-abcdef"
CHILD_TIMEOUT = 60
CLAIM = """
import sys
from pathlib import Path
from utils.runner import jobs

try:
    claimed = jobs.claim(Path(sys.argv[1]), "runner-1", "runner-1", 0.0)
except jobs.JobError as exc:
    print(f"refused: {exc}")
else:
    print(f"claimed: {claimed.id if claimed else None}")
"""
SERVE = """
import sys, time
from pathlib import Path
from utils.runner import jobs

with jobs.serving(Path(sys.argv[1]), "runner-1"):
    print("serving", flush=True)
    time.sleep(600)
"""


class _Queue(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "jobs"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _submit(self, hold: bool = False, at: float = NOW) -> jobs.Job:
        return jobs.submit(
            self.root,
            "/src/checkout",
            "compose-deploy",
            ["apps=web-app-dashboard"],
            hold,
            at,
        )


class TestUnsafeEntries(_Queue):
    def _claim_in_child(self) -> str:
        try:
            done = subprocess.run(
                [sys.executable, "-c", CLAIM, str(self.root)],
                cwd=PROJECT_ROOT,
                env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
                capture_output=True,
                text=True,
                timeout=CHILD_TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self.fail("the claim hung on a FIFO in the queue")
        return done.stdout.strip()

    def test_a_fifo_lock_refuses_the_claim_instead_of_hanging(self) -> None:
        self.root.mkdir()
        os.mkfifo(self.root / ".lock")
        self.assertRegex(
            self._claim_in_child(), r"^refused: .*\.lock is no regular file"
        )

    def test_a_fifo_record_is_skipped_instead_of_hanging_the_claim(self) -> None:
        good = self._submit()
        os.mkfifo(self.root / "jobs" / f"{STRAY_ID}.json")
        self.assertEqual(self._claim_in_child(), f"claimed: {good.id}")


class TestServing(_Queue):
    def test_a_killed_runner_process_no_longer_serves(self) -> None:
        with subprocess.Popen(
            [sys.executable, "-c", SERVE, str(self.root)],
            cwd=PROJECT_ROOT,
            env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
            stdout=subprocess.PIPE,
            text=True,
        ) as child:
            try:
                started = child.stdout.readline().strip()
                alive = jobs.is_serving(self.root, "runner-1")
            finally:
                child.kill()
        self.assertEqual([started, alive], ["serving", True])
        self.assertFalse(jobs.is_serving(self.root, "runner-1"))


if __name__ == "__main__":
    unittest.main()
