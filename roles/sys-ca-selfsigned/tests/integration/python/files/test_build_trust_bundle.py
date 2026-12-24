from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ca-selfsigned/files/shell/build-trust-bundle.sh"
LONG_AGO = 1_000_000_000


class TestBuildTrustBundle(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.folder = root / "ca trust"
        self.folder.mkdir()
        self.bundle = self.folder / "bundle.crt"
        self.own = root / "root ca.crt"
        self.own.write_text("OWN-CA\n")
        self.public = root / "public.crt"
        self.public.write_text("PUBLIC-ROOTS\n")

    def build(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(SCRIPT), str(self.bundle), str(self.own), str(self.public)],
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )

    def content(self) -> str:
        return self.bundle.read_text()  # nocheck: cache-read tempdir

    def test_unchanged_sources_report_no_change_and_leave_the_file_untouched(
        self,
    ) -> None:
        self.build()
        os.utime(self.bundle, (LONG_AGO, LONG_AGO))
        done = self.build()
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertEqual(self.bundle.stat().st_mtime, LONG_AGO)

    def test_a_new_root_ca_reaches_containers_through_the_file_they_already_mount(
        self,
    ) -> None:
        self.build()
        mounted = self.bundle.stat().st_ino
        self.own.write_text("NEW-CA\n")
        done = self.build()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotEqual(done.stdout, "", "the deploy sees no change to act on")
        self.assertEqual(self.content(), "NEW-CA\nPUBLIC-ROOTS\n")
        self.assertEqual(
            self.bundle.stat().st_ino,
            mounted,
            "a running container keeps the old inode and with it the old CA",
        )
        self.assertEqual(list(self.folder.iterdir()), [self.bundle])

    def test_a_missing_source_keeps_the_last_complete_bundle(self) -> None:
        self.build()
        self.public.unlink()
        done = self.build()
        self.assertNotEqual(done.returncode, 0, "an incomplete bundle passed")
        self.assertEqual(self.content(), "OWN-CA\nPUBLIC-ROOTS\n")
        self.assertEqual(list(self.folder.iterdir()), [self.bundle])


if __name__ == "__main__":
    unittest.main()
