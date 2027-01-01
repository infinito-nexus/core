# covers: utils/failover/swarm/shell.py
"""Run real commands through the failover suite's streaming runner."""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.failover.swarm import shell

SLOW_CHILD = Path(__file__).with_name("fixtures") / "slow_child.sh"


class TestStream(unittest.TestCase):
    def _stream(self, marker: Path, timeout: int) -> int:
        return shell.stream(
            ["sh", str(SLOW_CHILD), str(marker)], env=dict(os.environ), timeout=timeout
        )

    def test_a_command_over_its_limit_leaves_no_child_behind(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "survived"
            with self.assertRaises(subprocess.TimeoutExpired):
                self._stream(marker, 1)
            time.sleep(4)
            self.assertFalse(marker.exists())

    def test_a_command_within_its_limit_ends_by_itself(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "survived"
            self.assertEqual(self._stream(marker, 30), 0)
            self.assertTrue(marker.exists())


if __name__ == "__main__":
    unittest.main()
