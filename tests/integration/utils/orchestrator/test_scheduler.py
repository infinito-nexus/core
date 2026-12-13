from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.orchestrator import locks


class TestRunner(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lock_dir = Path(self.tmp.name)

    def test_a_second_stack_command_of_one_agent_waits_for_the_first(self) -> None:
        stack = locks.stack_file(self.lock_dir, "maintainer")
        with locks.hold(self.lock_dir, stack.stem):
            second = subprocess.Popen(["flock", str(stack), "true"])
            with self.assertRaises(subprocess.TimeoutExpired):
                second.wait(timeout=0.5)
        self.assertEqual(second.wait(timeout=5), 0)


if __name__ == "__main__":
    unittest.main()
