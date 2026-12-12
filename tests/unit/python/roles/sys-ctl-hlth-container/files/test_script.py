import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-hlth-container/files/shell/script.sh"

FAKE_CONTAINER = """#!/bin/sh
case "$1 $2" in
    "info --format") case "$3" in *LocalNodeState*) echo active ;; *) echo true ;; esac ;;
    "service ls") printf '%s\\n' "$FAKE_SERVICE_LS" ;;
    "service ps") printf '%s\\n' "$FAKE_SERVICE_PS" ;;
esac
"""


def swarm_check(service_ls: str, *tasks: str) -> int:
    """
    Args:
        service_ls: the ``container service ls`` line, name and replicas.
        tasks: ``container service ps`` lines, ``slot|desired|current``,
            newest task of a slot first.

    Returns:
        The exit code of the health check on a swarm manager.
    """
    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp, "container")
        fake.write_text(FAKE_CONTAINER, encoding="utf-8")
        fake.chmod(0o755)
        env = {
            **os.environ,
            "PATH": f"{tmp}:{os.environ['PATH']}",
            "FAKE_SERVICE_LS": service_ls,
            "FAKE_SERVICE_PS": "\n".join(tasks),
        }
        return subprocess.run(
            ["sh", str(SCRIPT)], env=env, capture_output=True, check=False
        ).returncode


class TestSwarmConvergence(unittest.TestCase):
    def test_a_one_off_task_restarting_after_a_clean_exit_converges(self):
        for current in ("Preparing 3 seconds ago", "Ready less than a second ago"):
            with self.subTest(current=current):
                self.assertEqual(
                    swarm_check(
                        "stack_runner 0/1",
                        f"stack_runner.1|Running|{current}",
                        "stack_runner.1|Shutdown|Complete 4 seconds ago",
                    ),
                    0,
                )

    def test_a_finished_one_shot_task_converges(self):
        self.assertEqual(
            swarm_check("stack_init 0/1", "stack_init.1|Shutdown|Complete 2 hours ago"),
            0,
        )

    def test_a_restart_stuck_for_minutes_is_flagged(self):
        self.assertEqual(
            swarm_check(
                "stack_runner 0/1",
                "stack_runner.1|Running|Preparing 5 minutes ago",
                "stack_runner.1|Shutdown|Complete 6 minutes ago",
            ),
            1,
        )

    def test_a_restart_after_a_failure_is_flagged(self):
        self.assertEqual(
            swarm_check(
                "stack_app 0/1",
                "stack_app.1|Running|Starting 2 seconds ago",
                "stack_app.1|Shutdown|Failed 3 seconds ago",
            ),
            1,
        )

    def test_a_first_start_without_a_clean_exit_is_flagged(self):
        self.assertEqual(
            swarm_check("stack_app 0/1", "stack_app.1|Running|Starting 2 seconds ago"),
            1,
        )


if __name__ == "__main__":
    unittest.main()
