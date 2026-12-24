import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = (
    PROJECT_ROOT / "roles/web-app-mediawiki/files/install/helpers/composer_install.sh"
)
STUBS = Path(__file__).parent / "fixtures"
INSTALL = (
    "composer install in OpenIDConnect, no dev, no plugins, stripped, as dev-REL1_43"
)


class TestComposerInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("composer", "php"):
            (self.bin / name).symlink_to(STUBS / f"{name}.sh")
        self.log = self.root / "calls.log"
        self.extension = self.root / "extensions" / "OpenIDConnect"
        self.extension.mkdir(parents=True)
        self.script = read_text(str(SCRIPT))
        self.assertIn("/tmp/", self.script)
        self.script = self.script.replace("/tmp/", f"{self.root}/")

    def install(self, fail):
        """Returns: exit code, status line and the calls of composer."""
        self.log.write_text("")
        done = subprocess.run(
            [
                *("bash", "-c", self.script, "composer_install.sh"),
                *(str(self.extension), "REL1_43", "OpenIDConnect"),
            ],
            env={
                **os.environ,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(self.log),
                "STUB_FAIL": fail,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        return done.returncode, done.stdout.strip(), calls

    def test_dependencies_are_installed_once_without_those_for_development(self):
        (self.extension / "composer.json").write_text("{}")
        self.assertEqual(
            self.install(fail="0"), (0, "COMPOSER_INSTALLED:OpenIDConnect", [INSTALL])
        )
        self.assertEqual(
            self.install(fail="0"), (0, "COMPOSER_PRESENT:OpenIDConnect", [])
        )

    def test_an_extension_without_dependencies_does_not_call_composer(self):
        self.assertEqual(
            self.install(fail="0"), (0, "COMPOSER_PRESENT:OpenIDConnect", [])
        )

    def test_a_failed_install_is_not_reported_as_done_and_is_tried_again(self):
        (self.extension / "composer.json").write_text("{}")
        code, status, _calls = self.install(fail="1")
        self.assertNotEqual(code, 0)
        self.assertEqual(status, "")
        self.assertEqual(self.install(fail="0")[1], "COMPOSER_INSTALLED:OpenIDConnect")


if __name__ == "__main__":
    unittest.main()
