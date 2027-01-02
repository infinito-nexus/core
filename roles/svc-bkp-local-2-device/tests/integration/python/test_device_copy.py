"""Only a copy that ran to its end carries the mark on the backup device."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.utils.rsync import standin_rsync

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-bkp-local-2-device/files/python/script.py"
MARK = "mark-of-the-test"
VERSIONS = "device/*/svc-bkp-local-2-device/*"


def copy(root: Path, rsync: dict[str, str]) -> subprocess.CompletedProcess:
    """
    Args:
        root: holds the source ``backup`` and the folder ``device``.
        rsync: the environment that holds its stand-in.

    Returns:
        The finished run of the script.
    """
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(root / "backup"), str(root / "device"), MARK],
        env={**os.environ, **rsync},
        capture_output=True,
        text=True,
        check=False,
    )


class TestTheCopyOnTheDevice(unittest.TestCase):
    def test_only_a_finished_copy_carries_the_mark(self) -> None:
        for end, content in ((0, ["host", MARK]), (23, [])):
            with self.subTest(rsync=end), tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                (root / "backup" / "host").mkdir(parents=True)
                (root / "device").mkdir()
                done = copy(root, standin_rsync(root, (end,)))
                self.assertEqual(done.returncode, 0 if end == 0 else 1, done.stderr)
                (version,) = root.glob(VERSIONS)
                self.assertEqual(
                    sorted(entry.name for entry in version.iterdir()), content
                )

    def test_a_copy_builds_on_the_version_before_it(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "backup" / "host").mkdir(parents=True)
            (root / "device").mkdir()
            rsync = standin_rsync(root)
            self.assertIn("previous versions path: None\n", copy(root, rsync).stdout)
            (first,) = root.glob(VERSIONS)
            first = first.rename(first.with_name("20260101000000"))
            self.assertIn(
                f"previous versions path: {first}\n", copy(root, rsync).stdout
            )


if __name__ == "__main__":
    unittest.main()
