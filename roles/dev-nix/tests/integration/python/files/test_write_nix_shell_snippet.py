from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/dev-nix/files/shell/write_nix_shell_snippet.sh"
PROFILE = "/nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh"
LONG_AGO = 1_000_000_000


class TestWriteNixShellSnippet(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        source = read_text(str(SCRIPT))
        self.assertIn(PROFILE, source)
        self.profile = root / "nix-daemon.sh"
        self.script = root / "write_nix_shell_snippet.sh"
        self.script.write_text(source.replace(PROFILE, str(self.profile)))
        self.snippet = root / "etc" / "profile.d" / "nix.sh"
        self.env = {"PATH": os.environ["PATH"], "TMPDIR": str(root)}

    def write(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.script), str(self.snippet)],
            env=self.env,
            umask=0o077,
            capture_output=True,
            text=True,
            check=False,
        )

    def login(self) -> subprocess.CompletedProcess:
        """Returns:
        A strict shell that sourced the snippet and printed NIX_READY.
        """
        return subprocess.run(
            ["sh", "-euc", '. "$1"; echo "${NIX_READY-no}"', "sh", str(self.snippet)],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_login_shell_picks_nix_up_as_soon_as_it_is_installed(self) -> None:
        self.write()
        without = self.login()
        self.assertEqual((without.returncode, without.stdout), (0, "no\n"))
        self.profile.write_text("NIX_READY=yes\n")
        self.assertEqual(self.login().stdout, "yes\n")

    def test_a_first_run_reports_a_change_and_every_user_can_read_the_file(
        self,
    ) -> None:
        done = self.write()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("[CHANGED]", done.stdout)
        self.assertEqual(oct(self.snippet.stat().st_mode & 0o777), "0o644")

    def test_a_second_run_reports_no_change_and_leaves_the_file_untouched(
        self,
    ) -> None:
        self.write()
        os.utime(self.snippet, (LONG_AGO, LONG_AGO))
        done = self.write()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("[CHANGED]", done.stdout)
        self.assertEqual(self.snippet.stat().st_mtime, LONG_AGO)

    def test_an_outdated_snippet_is_replaced(self) -> None:
        self.write()
        current = self.snippet.read_text()  # nocheck: cache-read tempdir
        self.snippet.write_text("export NIX_READY=stale\n")
        done = self.write()
        self.assertIn("[CHANGED]", done.stdout)
        self.assertEqual(
            self.snippet.read_text(),  # nocheck: cache-read tempdir
            current,
        )


if __name__ == "__main__":
    unittest.main()
