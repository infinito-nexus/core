from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT, read_text

from .._fake_bao import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    install,
    run,
)

if TYPE_CHECKING:
    import subprocess

SCRIPT = PROJECT_ROOT / "roles/web-app-openbao/files/shell/write-raft-snapshot.sh"
FIXTURES = Path(__file__).parent / "fixtures"
MACHINE_ID = "0123456789abcdef\n"
OLDER = "20260101000000-11"
NEWER = "20260102000000-12"


class TestWriteRaftSnapshot(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.env = install(self.scratch)
        (self.scratch / "machine-id").write_text(MACHINE_ID, encoding="utf-8")
        machine = hashlib.sha256(MACHINE_ID.encode()).hexdigest()
        self.app = self.scratch / "backups" / machine / "web-app-openbao"
        for name in (OLDER, NEWER):
            (self.app / name).mkdir(parents=True)
            (self.app / name / "ws-a.snap").write_bytes(b"older-snapshot")

    def snapshot(self, keep: int, **env: str) -> subprocess.CompletedProcess[str]:
        return run(
            [
                "sh",
                "-s",
                "--",
                str(self.scratch / "backups"),
                str(self.scratch / "machine-id"),
                "web-app-openbao",
                "openbao-cid",
                "b",
                str(keep),
            ],
            {**self.env, **env},
            stdin=read_text(str(SCRIPT)),
        )

    def held(self) -> list[str]:
        return sorted(
            path.relative_to(self.app).as_posix() for path in self.app.glob("*/*")
        )

    def test_an_empty_snapshot_pushes_out_no_older_one(self) -> None:
        done = self.snapshot(1, FAKE_BAO_SNAPSHOT="empty")
        self.assertEqual(self.held(), [f"{OLDER}/ws-a.snap", f"{NEWER}/ws-a.snap"])
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_a_transfer_that_breaks_off_pushes_out_no_older_one(self) -> None:
        container = self.scratch / "container"
        container.unlink()
        container.symlink_to(FIXTURES / "container_cut.sh")
        done = self.snapshot(1)
        self.assertEqual(self.held(), [f"{OLDER}/ws-a.snap", f"{NEWER}/ws-a.snap"])
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_a_folder_that_is_no_version_is_neither_counted_nor_pruned(self) -> None:
        manual = self.app / "manual"
        manual.mkdir()
        done = self.snapshot(2)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(manual.is_dir(), "a folder an operator made is gone")
        self.assertIn(f"{NEWER}/ws-a.snap", self.held())
        self.assertNotIn(f"{OLDER}/ws-a.snap", self.held())


if __name__ == "__main__":
    unittest.main()
