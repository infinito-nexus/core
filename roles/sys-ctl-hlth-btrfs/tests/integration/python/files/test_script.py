from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-hlth-btrfs/files/shell/script.sh"
STUB = Path(__file__).parent / "fixtures" / "btrfs.sh"
SYSTEM_DISK = "/dev/nvme0n1p2"
DATA_DISK = "/dev/sdb1"


class TestBtrfsHealth(unittest.TestCase):
    def check(self, *errors: str) -> tuple[int, list[str]]:
        """
        Args:
            errors: ``device:counter=value`` of every counter that is not 0.

        Returns:
            The exit status and the devices whose counters were read.
        """
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            (bin_dir / "btrfs").symlink_to(STUB)
            log = Path(tmp) / "devices.log"
            done = subprocess.run(
                ["bash", str(SCRIPT)],
                env={
                    "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                    "STUB_DEVICES": f"{SYSTEM_DISK} {DATA_DISK}",
                    "STUB_ERRORS": " ".join(errors),
                    "STUB_LOG": str(log),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            devices = log.read_text()  # nocheck: cache-read tempdir
        return done.returncode, devices.splitlines()

    def test_devices_whose_counters_are_all_zero_are_healthy(self) -> None:
        self.assertEqual(self.check(), (0, [SYSTEM_DISK, DATA_DISK]))

    def test_every_single_counter_can_report_a_device(self) -> None:
        for counter in ("write_io", "read_io", "flush_io", "corruption", "generation"):
            with self.subTest(counter=counter):
                code, _ = self.check(f"{DATA_DISK}:{counter}=10")
                self.assertEqual(code, 1, f"{counter} errors pass as healthy")

    def test_a_healthy_last_device_does_not_hide_the_errors_of_the_first(self) -> None:
        code, devices = self.check(f"{SYSTEM_DISK}:corruption=1")
        self.assertEqual(devices, [SYSTEM_DISK, DATA_DISK])
        self.assertEqual(code, 1, f"the errors of {SYSTEM_DISK} pass as healthy")


if __name__ == "__main__":
    unittest.main()
