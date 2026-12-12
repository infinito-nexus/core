from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "runner" / "dump_state.sh"
FIXTURES = Path(__file__).parent / "fixtures" / "dump_state"
LARGEST_DIRS = FIXTURES / "largest-dirs.sh"
TOP_DIRS = 2
SUB_DIRS = 4
SLOW_S = 1
SERIAL_S = TOP_DIRS * SUB_DIRS * SLOW_S
DEADLINE_S = 30
SERIAL_LISTING = 'du -xh --max-depth=2 "$1" 2>/dev/null | sort -h | tail -15'
PASS_THROUGH_SUDO = FIXTURES / "sudo.sh"
SLOW_WARM_UP_DU = FIXTURES / "slow-warm-up-du.sh"


class LargestDirsCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.tree = self.tmp / "tree"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.warm_log = self.tmp / "warm.log"
        for top in range(TOP_DIRS):
            for sub in range(SUB_DIRS):
                leaf = self.tree / f"top{top}" / f"sub{sub}" / "deep"
                leaf.mkdir(parents=True)
                (leaf / "data").write_bytes(b"x" * 4096 * (1 + top * SUB_DIRS + sub))
        self.stub("sudo", PASS_THROUGH_SUDO)
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_REAL_PATH": os.environ["PATH"],
            "STUB_WARM_LOG": str(self.warm_log),
            "STUB_SLOW_S": str(SLOW_S),
        }

    def stub(self, name: str, fixture: Path) -> None:
        """Put an executable stub in front of PATH.

        Args:
            name: command the stub replaces.
            fixture: the stub script.
        """
        (self.bin / name).symlink_to(fixture)

    def largest_dirs(self) -> subprocess.CompletedProcess[str]:
        """Run the function from dump_state.sh over the test tree.

        Returns:
            The finished bash process.
        """
        return subprocess.run(
            ["bash", str(LARGEST_DIRS), str(SCRIPT), str(self.tree)],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=DEADLINE_S,
            check=False,
        )


class TestLargestDirs(LargestDirsCase):
    def test_listing_matches_the_serial_du(self) -> None:
        expected = subprocess.run(
            ["bash", "-c", SERIAL_LISTING, "_", str(self.tree)],
            capture_output=True,
            text=True,
            timeout=DEADLINE_S,
            check=True,
        ).stdout
        done = self.largest_dirs()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, expected)

    def test_warm_up_walks_every_second_level_directory_in_parallel(self) -> None:
        self.stub("du", SLOW_WARM_UP_DU)
        started = time.monotonic()
        done = self.largest_dirs()
        elapsed = time.monotonic() - started
        self.assertEqual(done.returncode, 0, done.stderr)
        warmed = sorted(
            self.warm_log.read_text().splitlines()  # nocheck: cache-read  stub call log
        )
        self.assertEqual(
            warmed,
            sorted(
                str(self.tree / f"top{top}" / f"sub{sub}")
                for top in range(TOP_DIRS)
                for sub in range(SUB_DIRS)
            ),
        )
        self.assertLess(elapsed, SERIAL_S / 2)


if __name__ == "__main__":
    unittest.main()
