from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = (
    PROJECT_ROOT / "roles/svc-storage-nfs-client/files/shell/directory_delegations.sh"
)
PARAMETER = "/sys/module/nfsv4/parameters/directory_delegations"
REFUSES_EVERY_WRITE = "/proc/version"


class TestDirectoryDelegations(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = read_text(str(SCRIPT))
        self.assertIn(PARAMETER, source)
        self.parameter = root / "directory_delegations"
        self.script = root / SCRIPT.name
        self.script.write_text(source.replace(PARAMETER, str(self.parameter)))

    def align(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script)],
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )

    def value(self) -> str:
        return self.parameter.read_text()  # nocheck: cache-read tempdir

    def test_enabled_delegations_are_turned_off_and_reported_once(self) -> None:
        self.parameter.write_text("Y\n")
        first = self.align()
        self.assertEqual((first.returncode, first.stdout), (0, "CHANGED\n"))
        self.assertEqual(self.value(), "N\n")
        second = self.align()
        self.assertEqual((second.returncode, second.stdout), (0, ""), second.stderr)
        self.assertEqual(self.value(), "N\n")

    def test_a_kernel_without_the_parameter_needs_no_change(self) -> None:
        aligned = self.align()
        self.assertEqual((aligned.returncode, aligned.stdout), (0, ""), aligned.stderr)
        self.assertFalse(self.parameter.exists())

    def test_a_refused_write_fails_instead_of_reporting_a_change(self) -> None:
        self.parameter.symlink_to(REFUSES_EVERY_WRITE)
        aligned = self.align()
        self.assertNotEqual(aligned.returncode, 0)
        self.assertEqual(aligned.stdout, "")


if __name__ == "__main__":
    unittest.main()
