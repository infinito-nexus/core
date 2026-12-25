import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-friendica/files/shell/sync_addon.sh"
CONSOLE_STUB = Path(__file__).parent / "fixtures" / "console.sh"


class TestSyncAddon(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "calls.log"
        self.log.touch()
        self.addons = Path(tmp.name) / "enabled"

    def sync(self, desired, enabled, ignored):
        self.addons.write_text("".join(f"{name}\n" for name in enabled))
        return subprocess.run(
            ["bash", str(SCRIPT), f"env sh {CONSOLE_STUB}", "ldapauth", desired],
            env={
                **os.environ,
                "STUB_LOG": str(self.log),
                "STUB_ADDONS": str(self.addons),
                "STUB_IGNORED": ignored,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def lines(self, path):
        text = path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return text.splitlines()

    def test_an_enabled_addon_is_cycled_so_that_its_hooks_are_written_again(self):
        done = self.sync("true", ["markdown", "ldapauth"], ignored="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines(self.log), ["disable ldapauth", "enable ldapauth"])
        self.assertEqual(self.lines(self.addons), ["markdown", "ldapauth"])

    def test_an_unwanted_addon_is_disabled_and_its_neighbours_stay(self):
        done = self.sync("false", ["ldapauth", "ldapauth2"], ignored="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines(self.addons), ["ldapauth2"])

    def test_a_change_the_console_only_confirms_fails_the_deploy(self):
        for desired, enabled, ignored in (
            ("true", ["ldapauth2"], "enable"),
            ("false", ["ldapauth"], "disable"),
        ):
            with self.subTest(ignored=ignored):
                self.assertNotEqual(self.sync(desired, enabled, ignored).returncode, 0)


if __name__ == "__main__":
    unittest.main()
