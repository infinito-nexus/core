from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = (
    PROJECT_ROOT
    / "roles/svc-bkp-volume-2-local/files/shell/ensure_subject_subvolume.sh"
)
FIXTURES = Path(__file__).parent / "fixtures"
SUBVOLUME_INODE = "BTRFS_SUBVOLUME_INODE=256"
TIMEOUT = "DAEMON_TIMEOUT=120"
CONTENT = {".lock": "hidden", "volumes/app data/db": "rows"}
CONVERTIBLE_HOST = {
    "subvolume_inode": "0",
    "filesystem": "btrfs",
    "copy": "",
    "daemon": "",
}


@unittest.skipUnless(shutil.which("rsync"), "rsync is required to compare the copy")
class TestEnsureSubjectSubvolume(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "docker root"
        self.staging = self.tmp / "docker root.premigration"
        for name, text in CONTENT.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.original = self.root.stat().st_ino
        self.log = self.tmp / "systemctl.log"
        self.log.touch()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for program in ("docker", "systemctl", "findmnt", "btrfs", "cp", "sleep"):
            (self.bin / program).symlink_to(FIXTURES / "host.sh")

    def convert(self, **overrides: str) -> subprocess.CompletedProcess:
        host = CONVERTIBLE_HOST | overrides
        source = read_text(str(SCRIPT))
        for literal, value in (
            (SUBVOLUME_INODE, f"BTRFS_SUBVOLUME_INODE={host['subvolume_inode']}"),
            (TIMEOUT, "DAEMON_TIMEOUT=1"),
        ):
            source = source.replace(literal, value)
        script = self.tmp / "script.sh"
        script.write_text(source)
        return subprocess.run(
            ["bash", str(script)],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(self.log),
                "STUB_ROOT": str(self.root),
                "STUB_FILESYSTEM": host["filesystem"],
                "STUB_COPY": host["copy"],
                "STUB_DAEMON": host["daemon"],
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def systemctl_calls(self) -> list[str]:
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def assert_content_is_complete(self) -> None:
        content = {}
        for path in self.root.rglob("*"):  # nocheck: project-walk tempdir
            if path.is_file():
                name = str(path.relative_to(self.root))
                content[name] = path.read_text()  # nocheck: cache-read tempdir
        self.assertEqual(content, CONTENT)

    def test_the_converted_root_holds_everything_before_docker_starts(self) -> None:
        done = self.convert()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotEqual(self.root.stat().st_ino, self.original)
        self.assert_content_is_complete()
        self.assertFalse(self.staging.exists())
        self.assertEqual(
            self.systemctl_calls()[-2:],
            ["stop docker: .lock volumes", "start docker: .lock volumes"],
        )

    def test_a_host_with_nothing_to_convert_keeps_docker_running(self) -> None:
        for reason, host in {
            "already a subvolume": {"subvolume_inode": str(self.original)},
            "not on btrfs": {"filesystem": "ext4"},
        }.items():
            with self.subTest(reason=reason):
                done = self.convert(**host)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.systemctl_calls(), [])
                self.assertEqual(self.root.stat().st_ino, self.original)

    def test_a_root_mounted_on_its_own_is_left_in_place(self) -> None:
        mounted = self.bin / "mountpoint"
        mounted.write_text("#!/bin/sh\nexit 0\n")
        mounted.chmod(0o755)
        done = self.convert()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.systemctl_calls(), [])
        self.assertEqual(self.root.stat().st_ino, self.original)

    def test_the_only_copy_of_an_earlier_try_is_not_touched(self) -> None:
        self.staging.mkdir()
        (self.staging / "db").write_text("rows")
        done = self.convert()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual([path.name for path in self.staging.iterdir()], ["db"])
        self.assertEqual(self.systemctl_calls(), [])

    def test_a_failed_conversion_puts_the_original_tree_back(self) -> None:
        for reason, host in {
            "the copy fails": {"copy": "failing"},
            "a path is missing in the copy": {"copy": "short"},
            "docker does not answer": {"daemon": "silent"},
        }.items():
            with self.subTest(reason=reason):
                done = self.convert(**host)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertEqual(self.root.stat().st_ino, self.original)
                self.assert_content_is_complete()
                self.assertFalse(self.staging.exists())
                self.assertEqual(
                    self.systemctl_calls()[-1], "start docker: .lock volumes"
                )


if __name__ == "__main__":
    unittest.main()
