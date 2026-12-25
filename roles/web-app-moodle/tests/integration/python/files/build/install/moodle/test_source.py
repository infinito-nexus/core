import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

from .._plugin_install import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    STUBS,
)

SCRIPT = PROJECT_ROOT / "roles/web-app-moodle/files/build/install/moodle/source.sh"
RELEASE = ("public/version.php", "public/auth/manual/auth.php")


class TestSource(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.code = root / "moodle code"
        self.code.mkdir()
        (self.code / "dropped.php").touch()
        self.archive = root / "moodle.tgz"
        self.log = root / "calls.log"
        self.log.touch()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "curl").symlink_to(STUBS / "curl.sh")
        for name in ("composer", "file"):
            (bin_dir / name).symlink_to(STUBS / "record.sh")
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(root),
            "STUB_ARCHIVE": str(self.archive),
            "STUB_LOG": str(self.log),
            "MOODLE_CODE_DIR": str(self.code),
            "MOODLE_TARBALL_URL": "https://example.org/moodle.tgz",
            "MOODLE_VERSION_FILE": "public/version.php",
            "MOODLE_AUTH_SUBDIR": "public/auth",
        }

    def install(self, *files):
        if files:
            with tarfile.open(self.archive, "w:gz") as archive:
                for name in files:
                    archive.addfile(tarfile.TarInfo(f"moodle-5.3/{name}"), io.BytesIO())
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def dependencies_installed(self):
        return "composer " in self.log.read_text()  # nocheck: cache-read tempdir

    def test_a_release_replaces_the_former_code_and_gets_its_dependencies(self):
        done = self.install(*RELEASE)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.code / RELEASE[0]).is_file())
        self.assertFalse((self.code / "dropped.php").exists())
        self.assertTrue(self.dependencies_installed())

    def test_a_failed_download_keeps_the_former_code(self):
        self.assertNotEqual(self.install().returncode, 0)
        self.assertTrue((self.code / "dropped.php").exists())
        self.assertFalse(self.dependencies_installed())

    def test_an_archive_with_another_layout_fails_the_build(self):
        for name in RELEASE:
            with self.subTest(only=name):
                self.assertNotEqual(self.install(name).returncode, 0)
                self.assertFalse(self.dependencies_installed())


if __name__ == "__main__":
    unittest.main()
