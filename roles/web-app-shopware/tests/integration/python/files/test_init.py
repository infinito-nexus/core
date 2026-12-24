from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-shopware/files/shell/init.sh"
FIXTURES = Path(__file__).parent / "fixtures"
APP_ROOT = "/var/www/html"
IMAGE_VERSION = "6.7.13.0"
OLDER = "6.7.12.0"
INSTALL = "system:install"
UPDATE = "system:update:finish"
BUNDLES = "bundle:dump"


class TestInit(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.app = root / "html"
        self.shop = root / "shop"
        tools = root / "bin"
        self.administration = self.app / "public/bundles/administration"
        for folder in (self.administration, self.shop, tools):
            folder.mkdir(parents=True)
        (self.administration / "app.js").touch()
        self.marker = self.app / ".infinito/installed"
        self.console = self.shop / "console"
        self.console.touch()
        source = read_text(str(SCRIPT))
        self.assertIn(APP_ROOT, source)
        self.script = root / "init.sh"
        self.script.write_text(source.replace(APP_ROOT, str(self.app)))
        for name in ("php", "id"):
            (tools / name).symlink_to(FIXTURES / f"{name}.sh")
        for name in ("chown", "su", "sleep"):
            (tools / name).symlink_to(FIXTURES / "log_call.sh")
        self.calls = root / "calls"
        self.env = {
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "INIT_PHP_MEMORY_LIMIT": "512M",
            "STUB_SHOP": str(self.shop),
            "STUB_CALLS": str(self.calls),
            "STUB_UID": "33",
            "STUB_IMAGE_VERSION": IMAGE_VERSION,
            "STUB_BROKEN_PROGRAM": "",
            "STUB_BROKEN_COMMAND": "",
            "STUB_FAILURES": "0",
        }

    def start(self, **env: str) -> subprocess.CompletedProcess:
        self.console.write_text("")
        return subprocess.run(
            ["sh", str(self.script)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def succeed(self, **env: str) -> None:
        done = self.start(**env)
        self.assertEqual(done.returncode, 0, done.stderr)

    def commands(self) -> list[str]:
        """
        Returns:
            The console commands of the last start, without their arguments.
        """
        lines = self.console.read_text().splitlines()  # nocheck: cache-read tempdir
        return [line.split()[0] for line in lines]

    def recorded(self) -> str:
        return (self.shop / "version").read_text()  # nocheck: cache-read tempdir

    def installed(self, version: str) -> None:
        self.marker.parent.mkdir(exist_ok=True)
        self.marker.touch()
        (self.shop / "tables").touch()
        (self.shop / "version").write_text(version)

    def test_a_shop_that_either_volume_knows_is_not_installed_over(self) -> None:
        for lost in (self.marker, self.shop / "tables"):
            with self.subTest(lost=lost.name):
                self.installed(IMAGE_VERSION)
                lost.unlink()
                self.succeed()
                self.assertNotIn(INSTALL, self.commands())

    def test_a_database_that_gives_no_answer_is_not_taken_for_an_empty_one(
        self,
    ) -> None:
        for question in ("DB not reachable", "information_schema"):
            with self.subTest(question=question):
                done = self.start(STUB_BROKEN_PROGRAM=question)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertEqual(self.commands(), [])

    def test_a_fresh_shop_is_installed_but_not_updated(self) -> None:
        self.succeed()
        self.assertIn(INSTALL, self.commands())
        self.assertNotIn(UPDATE, self.commands())
        self.assertTrue(self.marker.exists(), "the next start asks the database again")

    def test_a_newer_image_updates_the_shop_and_its_plugins_once(self) -> None:
        for recorded in (OLDER, ""):
            with self.subTest(recorded=recorded):
                self.installed(recorded)
                self.succeed()
                for step in (UPDATE, "plugin:update:all"):
                    self.assertIn(step, self.commands())
                self.succeed()
                self.assertNotIn(UPDATE, self.commands())

    def test_a_broken_update_is_repeated_at_the_next_start(self) -> None:
        for step in (UPDATE, "plugin:update:all"):
            with self.subTest(step=step):
                self.installed(OLDER)
                broken = self.start(STUB_BROKEN_COMMAND=step, STUB_FAILURES="1")
                self.assertNotEqual(broken.returncode, 0, broken.stdout)
                self.assertEqual(self.recorded(), OLDER)
                self.succeed()
                self.assertIn(step, self.commands())
                self.assertEqual(self.recorded(), IMAGE_VERSION)

    def test_a_step_that_fails_for_a_moment_does_not_end_the_start(self) -> None:
        self.installed(IMAGE_VERSION)
        self.succeed(STUB_BROKEN_COMMAND=BUNDLES, STUB_FAILURES="4")
        self.assertEqual(self.commands().count(BUNDLES), 5)

    def test_a_step_that_keeps_failing_ends_the_start(self) -> None:
        self.installed(IMAGE_VERSION)
        done = self.start(STUB_BROKEN_COMMAND=BUNDLES, STUB_FAILURES="9")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn(BUNDLES, done.stderr)
        self.assertEqual(self.commands()[-1], BUNDLES)

    def test_a_shop_without_its_administration_does_not_go_online(self) -> None:
        self.installed(IMAGE_VERSION)
        (self.administration / "app.js").unlink()
        for state in ("empty", "absent"):
            with self.subTest(administration=state):
                done = self.start()
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn("public/bundles/administration", done.stderr)
            if state == "empty":
                self.administration.rmdir()

    def test_root_only_prepares_the_volumes_for_the_web_user(self) -> None:
        self.succeed(STUB_UID="0")
        self.assertEqual(self.commands(), [])
        self.assertTrue(self.marker.parent.is_dir(), "nothing can hold the marker")
        self.assertEqual(
            self.calls.read_text().splitlines()[-1],  # nocheck: cache-read tempdir
            f"su -s /bin/sh www-data {self.script}",
        )


if __name__ == "__main__":
    unittest.main()
