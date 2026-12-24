from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-svc-compose/files/shell/swarm/job_state.sh"
STUB = Path(__file__).parent / "fixtures" / "container.sh"
JOB = "akaunting_setup"
SUCCEEDED = 0
PENDING = 1
STOPPED = 2


class TestJobState(unittest.TestCase):
    def poll(self, *tasks: str) -> subprocess.CompletedProcess[str]:
        """
        Args:
            tasks: ``current state`` and ``error`` of every task, newest first.
        """
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "container").symlink_to(STUB)
            return subprocess.run(
                ["sh", str(SCRIPT)],
                env={
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "JOB": JOB,
                    "STUB_JOB": JOB,
                    "STUB_TASKS": "".join(f"{task}\n" for task in tasks),
                },
                capture_output=True,
                text=True,
                check=False,
            )

    def test_a_finished_attempt_after_a_failed_one_is_a_success(self) -> None:
        done = self.poll(
            "Complete 3 seconds ago ",
            'Failed 40 seconds ago "task: non-zero exit (1)"',
        )
        self.assertEqual(done.returncode, SUCCEEDED, done.stderr)

    def test_an_older_success_does_not_end_the_wait_for_the_running_attempt(
        self,
    ) -> None:
        done = self.poll("Running 2 seconds ago ", "Complete 5 minutes ago ")
        self.assertEqual(done.returncode, PENDING, done.stderr)

    def test_a_failed_attempt_shows_its_error_and_waits_for_the_next_one(self) -> None:
        for attempt in (
            'Failed 1 second ago "task: non-zero exit (1)"',
            'Rejected 1 second ago "No such image: example/app:1"',
        ):
            with self.subTest(attempt=attempt):
                done = self.poll(attempt)
                self.assertEqual(done.returncode, PENDING, done.stderr)
                self.assertIn(attempt, done.stderr)

    def test_a_job_that_was_shut_down_ends_the_wait_as_a_failure(self) -> None:
        done = self.poll("Shutdown 4 seconds ago ")
        self.assertEqual(done.returncode, STOPPED, done.stderr)

    def test_a_job_without_a_task_yet_is_waited_for(self) -> None:
        self.assertEqual(self.poll().returncode, PENDING, "the wait ended too early")


if __name__ == "__main__":
    unittest.main()
