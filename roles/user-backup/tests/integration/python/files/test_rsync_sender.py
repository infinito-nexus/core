from __future__ import annotations

import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SENDER = PROJECT_ROOT / "roles" / "user-backup" / "files" / "shell" / "rsync_sender.sh"
PULL_FLAGS = "-lHogDtpAXre.iLsfxCIvu"
REFUSED = "rsync_sender: refused"


@unittest.skipUnless(
    shutil.which("rsync") and shutil.which("bash") and shutil.which("realpath"),
    "rsync, bash and realpath are required for the rsync sender test",
)
class TestRsyncSender(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="rsync-sender-"))
        self.root = self.work / "backups"
        self.type_dir = self.root / "hash" / "backup-docker-to-local"
        self.source = self.type_dir / "20260101000000"
        (self.source / "data").mkdir(parents=True)
        (self.source / "data" / "file.txt").write_text("payload")
        self.outside = self.work / "outside"
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text("outside")

    def tearDown(self) -> None:
        shutil.rmtree(self.work, ignore_errors=True)

    def _sender(
        self, *words: str, root: str | None = None
    ) -> subprocess.CompletedProcess:
        return self._sender_argv(root or str(self.root), " ".join(words))

    def _sender_argv(self, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SENDER), *argv],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def _assert_refused(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(REFUSED, result.stderr)

    def test_pull_through_sender_delivers_the_tree(self) -> None:
        fake_ssh = self.work / "fake-ssh"
        fake_ssh.write_text(
            "#!/bin/sh\n"
            "shift\n"
            'command="$*"\n'
            f'exec bash "{SENDER}" "{self.root}" "${{command#rsync }}"\n'
        )
        fake_ssh.chmod(fake_ssh.stat().st_mode | stat.S_IXUSR)
        dest = self.work / "dest"
        result = subprocess.run(
            [
                "rsync",
                "-aH",
                "--partial",
                "--info=stats2",
                "--numeric-ids",
                "--delete",
                "--delete-excluded",
                "--timeout=300",
                "-e",
                str(fake_ssh),
                f"fakehost:{self.source}/",
                f"{dest}/",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
        pulled = dest / "data" / "file.txt"
        with pulled.open(encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "payload")

    def test_puller_flag_block_passes_validation(self) -> None:
        result = self._sender(
            "--server",
            "--sender",
            PULL_FLAGS,
            "--timeout=300",
            "--numeric-ids",
            "--info=STATS2",
            ".",
            f"{self.source}/",
        )
        self.assertNotIn(REFUSED, result.stderr)

    def test_refuses_sources_and_options_outside_the_read_only_pull(self) -> None:
        source = f"{self.source}/"
        escape = self.type_dir / "zz-escape"
        escape.symlink_to(self.outside)
        log_target = self.work / "written-as-root.log"
        cases = {
            "second source": (".", f"{self.outside}/", source),
            "source outside root": (".", f"{self.outside}/"),
            "symlink out of root": (".", f"{escape}/"),
            "dot-dot traversal": (".", f"{self.root}/../outside/"),
            "root itself": (".", f"{self.root}/"),
            "missing trailing slash": (".", str(self.source)),
            "log file write": (f"--log-file={log_target}", ".", source),
            "remove source files": ("--remove-source-files", ".", source),
            "copy devices": ("--copy-devices", ".", source),
            "files from": (f"--files-from={self.outside}/secret.txt", ".", source),
            "glob source": (".", f"{self.type_dir}/*/"),
        }
        for name, tail in cases.items():
            with self.subTest(case=name):
                self._assert_refused(
                    self._sender("--server", "--sender", PULL_FLAGS, *tail)
                )
        self.assertFalse(log_target.exists())
        self.assertTrue((self.source / "data" / "file.txt").exists())

    def test_refuses_short_flags_that_leave_the_tree_or_hide_the_argv(self) -> None:
        source = f"{self.source}/"
        for name, flags in {
            "follow symlinks": "-Lre.iLsfxCIvu",
            "follow dir symlinks": "-kre.iLsfxCIvu",
            "protect args": "-sre.iLsfxCIvu",
        }.items():
            with self.subTest(case=name):
                self._assert_refused(
                    self._sender("--server", "--sender", flags, ".", source)
                )

    def test_refuses_receiver_mode(self) -> None:
        self._assert_refused(
            self._sender(
                "--server", "--numeric-ids", PULL_FLAGS, ".", f"{self.source}/"
            )
        )

    def test_refuses_a_backup_root_with_whitespace(self) -> None:
        self._assert_refused(
            self._sender(
                "--server",
                "--sender",
                PULL_FLAGS,
                ".",
                f"{self.source}/",
                root=f"{self.root} {self.outside}",
            )
        )

    def test_refuses_a_command_split_across_arguments(self) -> None:
        self._assert_refused(
            self._sender_argv(
                str(self.root),
                "--server",
                "--sender",
                PULL_FLAGS,
                ".",
                f"{self.source}/",
            )
        )


if __name__ == "__main__":
    unittest.main()
