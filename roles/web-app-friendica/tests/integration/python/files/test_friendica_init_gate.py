from __future__ import annotations

import fcntl
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache.files import PROJECT_ROOT, read_text

GATE = read_text(
    str(PROJECT_ROOT / "roles/web-app-friendica/files/shell/friendica-init-gate.sh")
)
APP_DIR_LINE = 'APP_DIR="/var/www/html"'
UPSTREAM_EXEC = "exec /entrypoint.sh"
INIT_LOCK = "friendica-init-sync.lock"
CONFIG = "config/local.config.php"
COPIES = "upstream copies the release"
SKIPS = "upstream takes the copy for finished"


class TestFriendicaInitGate(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.app_dir = root / "html"
        (self.app_dir / "config").mkdir(parents=True)
        entrypoint = root / "entrypoint.sh"
        entrypoint.write_text(
            f'#!/bin/sh\nflock -n "{self.app_dir}/{INIT_LOCK}" true || exit 1\n'
            f'if [ -f "{self.app_dir}/VERSION" ]; then echo "{SKIPS}"; '
            f'else echo "{COPIES}"; fi\n'
        )
        entrypoint.chmod(0o755)
        self.assertEqual(GATE.count(APP_DIR_LINE), 1)
        self.assertEqual(GATE.count(UPSTREAM_EXEC), 1)
        self.gate = root / "gate.sh"
        self.gate.write_text(
            GATE.replace(APP_DIR_LINE, f'APP_DIR="{self.app_dir}"').replace(
                UPSTREAM_EXEC, f"exec {entrypoint}"
            )
        )

    def _start(self, *files: str) -> subprocess.Popen[str]:
        """
        Args:
            files: paths below the application directory that exist beforehand.

        Returns:
            The started gate, with TASK_SLOT unset as in compose mode.
        """
        for name in files:
            (self.app_dir / name).write_text("2026.05")
        env = {name: value for name, value in os.environ.items() if name != "TASK_SLOT"}
        process = subprocess.Popen(
            ["sh", str(self.gate), "apache2-foreground"],
            env={**env, "FRIENDICA_CONFIG_FILE": str(self.app_dir / CONFIG)},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        return process

    def _assert_upstream(self, process: subprocess.Popen[str], outcome: str) -> None:
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 0, err)
        self.assertEqual(out.strip(), outcome)

    def test_a_first_start_that_was_cut_short_is_repeated(self) -> None:
        self._assert_upstream(self._start("VERSION"), COPIES)

    def test_a_config_without_content_counts_as_missing(self) -> None:
        (self.app_dir / CONFIG).touch()

        self._assert_upstream(self._start("VERSION"), COPIES)

        self.assertFalse((self.app_dir / CONFIG).exists())

    def test_an_installed_volume_is_left_alone(self) -> None:
        for config in (CONFIG, "config/local.ini.php", ".htconfig.php"):
            with self.subTest(config=config):
                self._assert_upstream(self._start("VERSION", config), SKIPS)
                (self.app_dir / config).unlink()

    def test_an_empty_volume_is_left_to_upstream(self) -> None:
        self._assert_upstream(self._start(), COPIES)

    def test_a_running_first_start_is_waited_for_and_not_repeated(self) -> None:
        with (self.app_dir / INIT_LOCK).open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            process = self._start("VERSION")
            with self.assertRaises(subprocess.TimeoutExpired):
                process.wait(timeout=1)
            (self.app_dir / CONFIG).write_text("<?php")
        self._assert_upstream(process, SKIPS)


if __name__ == "__main__":
    unittest.main()
