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

BUILD = PROJECT_ROOT / "roles/web-app-moodle/files/build"
SCRIPT = BUILD / "install/moodle/upgrade-path.sh"
ENVIRONMENT = """<COMPATIBILITY_MATRIX>
  <MOODLE version="4.5" requires="4.1.2">
  <MOODLE version="5.3" requires="4.4">
  <MOODLE version="5.10" requires="5.3">
</COMPATIBILITY_MATRIX>
"""


def version(release):
    return f"<?php\n$version = 1.00;\n$release  = '{release}+ (Build: 20261221)';\n"


class TestUpgradePath(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.code = self.root / "moodle code"
        (self.code / "public/admin").mkdir(parents=True)
        (self.code / "public/admin/environment.xml").write_text(ENVIRONMENT)
        (self.code / "public/version.php").write_text(version("5.3.1"))
        (self.root / "curl").symlink_to(STUBS / "curl.sh")
        self.archive = self.root / "moodle.tgz"
        self.path = self.root / "upgrade-path"
        self.transit = self.root / "transit"

    def offer(self, release):
        with tarfile.open(self.archive, "w:gz") as archive:
            for name, content in (
                ("version.php", version(release)),
                ("mod/forum/version.php", version("1.0.0")),
                ("admin/environment.xml", ENVIRONMENT),
            ):
                entry = tarfile.TarInfo(f"moodle/{name}")
                entry.size = len(content)
                archive.addfile(entry, io.BytesIO(content.encode()))

    def build(self, pinned, transit):
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                **os.environ,
                "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
                "TMPDIR": str(self.root),
                "STUB_ARCHIVE": str(self.archive),
                "MOODLE_CODE_DIR": str(self.code),
                "MOODLE_VERSION_FILE": "public/version.php",
                "MOODLE_RELEASE": pinned,
                "MOODLE_RELEASE_LIB": str(BUILD / "moodle/release.sh"),
                "MOODLE_TRANSIT_DIR": str(self.transit),
                "MOODLE_TRANSIT_RELEASE": transit,
                "MOODLE_TRANSIT_TARBALL_URL": "https://example.org/moodle.tgz",
                "MOODLE_UPGRADE_PATH": str(self.path),
            },
            umask=0o077,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_path_names_both_releases_with_their_oldest_source(self):
        self.offer("4.5.15")
        done = self.build("5.3.1", "4.5.15")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.path.read_text(),  # nocheck: cache-read tempdir
            "4.5.15 4.1.2\n5.3.1 4.4.0\n",
        )

    def test_the_files_of_the_path_are_readable_whatever_the_umask_of_the_build(self):
        self.offer("4.5.15")
        self.build("5.3.1", "4.5.15")
        for file in (self.path, self.transit / "4.5.15.tar.gz"):
            with self.subTest(file=file.name):
                self.assertTrue(file.stat().st_mode & 0o004)

    def test_a_transit_that_is_not_older_than_the_pinned_release_is_refused(self):
        for transit in ("5.3.1", "5.10.0"):
            with self.subTest(transit=transit):
                self.offer(transit)
                self.assertNotEqual(self.build("5.3.1", transit).returncode, 0)
                self.assertFalse(self.path.exists())

    def test_code_of_another_release_than_named_is_refused(self):
        self.offer("4.5.14")
        self.assertNotEqual(self.build("5.3.1", "4.5.15").returncode, 0)
        self.offer("4.5.15")
        self.assertNotEqual(self.build("5.3.2", "4.5.15").returncode, 0)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
