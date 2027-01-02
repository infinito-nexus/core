import json
import os
import shutil
import subprocess
import unittest

from . import PROJECT_ROOT

FIXTURE = (
    PROJECT_ROOT / "roles/web-app-semaphore/tests/e2e/playwright/workspace-fixture.js"
)
WORKSPACE_UTILS = (
    PROJECT_ROOT / "roles/test-e2e-playwright/files/personas/utils/workspace.js"
)
INTERNALS = PROJECT_ROOT / "tests/unit/javascript/utils/internals.js"
DRIVER = (
    PROJECT_ROOT
    / "roles/web-app-semaphore/tests/integration/python/fixtures/output_tail.js"
)
RED = "\x1b[0;31m"
RESET = "\x1b[0m"
FATAL = "fatal: [192.0.2.20]: FAILED! => changed=false"
REASON = "  - 'usage.py: FileNotFoundError'"


def recap(count: int) -> list[str]:
    """Args:
        count: the number of lines.

    Returns:
        Distinct profile lines of the kind Ansible prints after a failure.
    """
    return [f"task {index} ------------------ 0.{index:02d}s" for index in range(count)]


def failed_run(recap_lines: int) -> list[str]:
    """Args:
        recap_lines: the number of profile lines that follow the failure.

    Returns:
        The output lines of a task whose failure Ansible printed in red,
        one colour sequence per line, above `recap_lines` profile lines.
    """
    return [
        "PLAY [count] ******",
        *(f"{RED}{line}{RESET}" for line in (FATAL, "  msg:", REASON)),
        "PLAY RECAP ******",
        *recap(recap_lines),
    ]


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestOutputTailKeepsTheFailure(unittest.TestCase):
    def _tail(self, lines: list[str]) -> list[str]:
        """Args:
            lines: the output lines of a task.

        Returns:
            The lines of the text `outputTail` of workspace-fixture.js builds from them.
        """
        proc = subprocess.run(
            ["node", str(DRIVER)],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "LINES": json.dumps(lines),
                "FIXTURE": str(FIXTURE),
                "WORKSPACE_UTILS": str(WORKSPACE_UTILS),
                "INTERNALS": str(INTERNALS),
            },
            timeout=60,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout).split("\n")

    def test_a_failure_above_the_tail_keeps_its_reason(self) -> None:
        tail = self._tail(failed_run(60))
        self.assertIn(FATAL, tail)
        self.assertIn(REASON, tail)
        self.assertLess(tail.index(FATAL), tail.index(REASON))

    def test_a_failure_inside_the_tail_appears_once(self) -> None:
        tail = self._tail(failed_run(5))
        self.assertEqual(sum(FATAL in line for line in tail), 1)

    def test_negative_control_a_run_without_failure_keeps_only_the_tail(self) -> None:
        lines = recap(80)
        tail = self._tail(lines)
        self.assertNotIn(lines[0], tail)
        self.assertEqual(tail, lines[-len(tail) :])


if __name__ == "__main__":
    unittest.main()
