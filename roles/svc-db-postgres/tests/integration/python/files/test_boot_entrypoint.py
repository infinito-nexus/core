from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-db-postgres/files/shell/boot-entrypoint.sh"
FIXTURES = Path(__file__).parent / "fixtures"
SERVER = ["postgres", "-c", "log_line_prefix=%m [%p] "]


class TestBootEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data dir"
        self.data.mkdir()
        self.lock = self.data / "postmaster.pid"
        self.argv = self.root / "argv"
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker-entrypoint.sh").symlink_to(FIXTURES / "argv.sh")
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    def boot(self) -> list[str]:
        subprocess.run(
            ["sh", str(SCRIPT), *SERVER],
            env={
                "PATH": self.path,
                "PGDATA": str(self.data),
                "STUB_ARGV": str(self.argv),
            },
            capture_output=True,
            check=True,
        )
        return self.argv.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_the_empty_lock_file_of_a_power_loss_is_removed(self) -> None:
        self.lock.touch()
        self.boot()
        self.assertFalse(
            self.lock.exists(), "PostgreSQL refuses to start on an empty postmaster.pid"
        )

    def test_the_lock_file_of_a_server_is_kept(self) -> None:
        self.lock.write_text("1\n")
        self.boot()
        self.assertTrue(
            self.lock.exists(), "a second server could start on the same data"
        )

    def test_a_first_start_hands_the_server_arguments_on_unchanged(self) -> None:
        self.assertEqual(self.boot(), SERVER)


if __name__ == "__main__":
    unittest.main()
