from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = "scripts/tests/workspace/base/01_install.sh"
HELPER = "roles/update/files/shell/pacman_xfer.sh"
PACKAGE_SCRIPT = "scripts/install/package.sh"
NO_OP = PROJECT_ROOT / "tests/integration/scripts/tests/code/fixtures/run/noop.sh"
TOOLS = ("bash", "dirname", "env", "grep", "install", "sed")
PACMAN_CONF = """\
[options]
HoldPkg = pacman glibc
#XferCommand = /usr/bin/curl -L -C - -f -o %o %u

[core]
Include = /etc/pacman.d/mirrorlist
"""


class TestWorkspaceInstall(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.conf = self.root / "pacman.conf"
        self.conf.write_text(PACMAN_CONF)
        self.installed = self.root / "pacman-xfer"
        script = self.root / SCRIPT
        text = read_text(str(PROJECT_ROOT / SCRIPT))
        for path, copy in (
            ("/etc/pacman.conf", self.conf),
            ("/usr/bin/pacman-xfer", self.installed),
        ):
            self.assertIn(path, text)
            text = text.replace(path, str(copy))
        self.assertNotRegex(text, r"\s/(etc|usr)/")
        self.place(SCRIPT).write_text(text)
        shutil.copy(PROJECT_ROOT / HELPER, self.place(HELPER))
        self.place(PACKAGE_SCRIPT).symlink_to(NO_OP)
        self.place("default.env").write_text(
            f"INFINITO_PACKAGE_INSTALL_SCRIPT={PACKAGE_SCRIPT}\n"
        )
        self.place("scripts/tests/workspace/utils/common.sh").write_text(
            f'REPO_ROOT="{self.root}"\n'
        )
        self.script = script
        self.place("bin/make").symlink_to(NO_OP)
        for tool in TOOLS:
            (self.root / "bin" / tool).symlink_to(shutil.which(tool))

    def place(self, name: str) -> Path:
        """Return the path of a file below the test checkout, with its folder made.

        Args:
            name: path relative to the checkout.
        """
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def run_script(self) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if k != "BASH_ENV"}
        return subprocess.run(
            ["bash", str(self.script)],
            env=env | {"PATH": str(self.root / "bin")},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_pacman_downloads_through_the_retrying_helper(self) -> None:
        self.place("bin/pacman").symlink_to(NO_OP)
        line = f"XferCommand = {self.installed} %o %u next-mirror\n"
        expected = PACMAN_CONF.replace("[options]\n", f"[options]\n{line}")
        for run in "first", "second":
            with self.subTest(run=run):
                done = self.run_script()
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(line, done.stdout)
                self.assertEqual(
                    self.conf.read_text(),  # nocheck: cache-read  rewritten per run
                    expected,
                )
        self.assertTrue(os.access(self.installed, os.X_OK))
        self.assertEqual(
            read_text(str(self.installed)), read_text(str(PROJECT_ROOT / HELPER))
        )

    def test_a_config_that_cannot_take_the_helper_stops_the_script(self) -> None:
        self.place("bin/pacman").symlink_to(NO_OP)
        self.conf.write_text("[core]\n")
        self.assertNotEqual(self.run_script().returncode, 0)

    def test_a_system_without_pacman_is_left_alone(self) -> None:
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(read_text(str(self.conf)), PACMAN_CONF)
        self.assertFalse(self.installed.exists())


if __name__ == "__main__":
    unittest.main()
