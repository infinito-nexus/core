# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/receive_files.sh utils/kubernetes/backup/programs.py

from __future__ import annotations

import hashlib
import io
import os
import stat
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils.kubernetes.backup.programs import program

NOBODY = 65534
IS_ROOT = os.geteuid() == 0


class TestReceive(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.volume = root / "volume"
        self.volume.mkdir()
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as pack:
            entry = tarfile.TarInfo("new")
            entry.mode = 0o666
            pack.addfile(entry)
        self.stream = archive.getvalue()
        locked = self.volume / "locked" / "inner"
        locked.mkdir(parents=True)
        (locked / "old").write_text("old")
        if IS_ROOT:
            root.chmod(0o755)
            for path in (self.volume, locked.parent, locked, locked / "old"):
                os.chown(path, NOBODY, NOBODY)
        for folder in (locked, locked.parent):
            folder.chmod(0o500)
            self.addCleanup(self.unlock, folder)

    @staticmethod
    def unlock(folder: Path) -> None:
        if folder.exists():
            folder.chmod(0o700)

    def receive(self, stream: bytes) -> subprocess.CompletedProcess[bytes]:
        account = {"user": NOBODY, "group": NOBODY, "extra_groups": []}
        return subprocess.run(
            ["bash", "-c", program("receive_files.sh"), "bash", str(self.volume)],
            input=stream,
            capture_output=True,
            check=False,
            **(account if IS_ROOT else {}),
        )

    def test_read_only_folders_make_room(self) -> None:
        done = self.receive(self.stream)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([path.name for path in self.volume.iterdir()], ["new"])
        self.assertEqual(
            done.stdout.decode(), f"{hashlib.sha256(self.stream).hexdigest()}  -\n"
        )

    def test_a_file_is_private_until_it_gets_its_rights(self) -> None:
        self.receive(self.stream)
        state = (self.volume / "new").stat()
        self.assertEqual(stat.S_IMODE(state.st_mode), 0o600)

    def test_a_stream_that_is_no_archive_fails(self) -> None:
        self.assertNotEqual(self.receive(b"no archive" * 1024).returncode, 0)


if __name__ == "__main__":
    unittest.main()
