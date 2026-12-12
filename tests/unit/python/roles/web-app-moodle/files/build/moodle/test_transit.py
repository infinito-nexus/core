import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

BUILD = PROJECT_ROOT / "roles/web-app-moodle/files/build/moodle"
TRANSIT = BUILD / "transit.sh"
RELEASE_LIB = BUILD / "release.sh"

UPGRADE_PATH = "4.5.15 4.1.2\n5.3.0 4.4.0\n"
SITE_RELEASE_SCRIPT = "/usr/local/bin/moodle-site-release.php"
PHP_STUB = """#!/usr/bin/env bash
if [ "$1" = "${MOODLE_SITE_RELEASE_SCRIPT}" ]; then
  printf '%s' "${STUB_SITE_RELEASE}"
  exit "${STUB_SITE_RC}"
fi
tree="$(dirname "$(dirname "$(dirname "$1")")")"
release="$(sed -n "s/^\\$release *= *'\\([^ ']*\\).*/\\1/p" "${tree}/version.php")"
config=absent
if [ -f "${tree}/config.php" ]; then config=present; fi
printf '%s|objectfs=%s|config=%s|%s\\n' "${release}" "${MOODLE_OBJECTFS_ENABLED:-unset}" "${config}" "${*:2}" >> "${STUB_PHP_LOG}"
exit "${STUB_UPGRADE_RC}"
"""


def version_php(release):
    return f"<?php\n$release  = '{release} (Build: 20261005)';\n"


class TestMoodleTransit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.code = self.root / "code"
        self.code.mkdir()
        (self.code / "config.php").write_text("<?php\n")
        self.transit = self.root / "transit"
        self.transit.mkdir()
        self.pack_transit("4.5.15")
        self.upgrade_path = self.root / "upgrade-path"
        self.upgrade_path.write_text(UPGRADE_PATH)
        self.marker = self.root / "data/.objectfs.installed"
        self.marker.parent.mkdir()
        self.php_log = self.root / "php.log"
        self.php_log.touch()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        php = bin_dir / "php"
        php.write_text(PHP_STUB)
        php.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "MOODLE_CODE_DIR": str(self.code),
            "MOODLE_DATA_DIR": str(self.marker.parent),
            "MOODLE_RELEASE": "5.3.0",
            "MOODLE_RELEASE_LIB": str(RELEASE_LIB),
            "MOODLE_TRANSIT_DIR": str(self.transit),
            "MOODLE_UPGRADE_PATH": str(self.upgrade_path),
            "MOODLE_CLI_RELPATH": "admin/cli",
            "MOODLE_SITE_RELEASE_SCRIPT": SITE_RELEASE_SCRIPT,
            "MOODLE_OBJECTFS_ENABLED": "true",
            "MOODLE_OBJECTFS_READY_FILE": str(self.marker),
            "STUB_PHP_LOG": str(self.php_log),
            "STUB_SITE_RC": "0",
            "STUB_UPGRADE_RC": "0",
        }

    def pack_transit(self, release):
        with tarfile.open(self.transit / f"{release}.tar.gz", "w:gz") as archive:
            for name, content in {
                "version.php": version_php(release),
                "admin/cli/upgrade.php": "<?php\n",
            }.items():
                data = content.encode()
                member = tarfile.TarInfo(f"moodle-{release}/{name}")
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))

    def run_transit(self, site, **env):
        return subprocess.run(
            ["bash", str(TRANSIT)],
            env={**self.env, "STUB_SITE_RELEASE": site, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def upgrades(self):
        return self.php_log.read_text().splitlines()  # nocheck: cache-read  the php stub appends to this tempdir log while the test runs

    def test_a_database_without_a_site_goes_to_the_install_untouched(self):
        done = self.run_transit("")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.upgrades(), [])

    def test_a_database_without_a_site_drops_the_objectfs_marker_the_volume_kept(self):
        self.marker.touch()
        done = self.run_transit("")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.marker.exists())

    def test_a_database_without_a_site_refuses_to_install_over_the_files_of_one(self):
        stored = self.marker.parent / "filedir/ab/cd/abcd0123"
        stored.parent.mkdir(parents=True)
        stored.write_text("content")
        done = self.run_transit("")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("filedir", done.stderr)
        self.assertTrue(stored.exists())

    def test_an_empty_filedir_left_by_a_fresh_volume_goes_to_the_install(self):
        (self.marker.parent / "filedir").mkdir()
        done = self.run_transit("")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_an_installed_site_keeps_its_objectfs_marker(self):
        self.marker.touch()
        done = self.run_transit("5.3.0 (Build: 20261005)")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.marker.exists())

    def test_a_site_on_the_pinned_release_needs_no_transit(self):
        done = self.run_transit("5.3 (Build: 20261005)")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.upgrades(), [])

    def test_a_site_at_the_minimum_source_upgrades_without_a_transit(self):
        done = self.run_transit("4.5.4 (Build: 20240610)")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.upgrades(), [])

    def test_a_site_below_the_minimum_source_passes_through_the_transit_release(self):
        done = self.run_transit("4.3.2+ (Build: 20240101)")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.upgrades(),
            ["4.5.15|objectfs=false|config=present|--non-interactive"],
        )
        self.assertIn("Moodle database upgraded from 4.3.2 to 4.5.15", done.stdout)

    def test_a_failed_transit_upgrade_fails_the_step(self):
        done = self.run_transit("4.3.2", STUB_UPGRADE_RC="1")
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("Moodle database upgraded", done.stdout)

    def test_a_site_older_than_every_upgrade_source_stops_without_an_upgrade(self):
        done = self.run_transit("3.11.8")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("3.11.8", done.stderr)
        self.assertEqual(self.upgrades(), [])

    def test_a_site_newer_than_the_image_refuses_the_downgrade(self):
        done = self.run_transit("5.10.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("5.10.0", done.stderr)
        self.assertEqual(self.upgrades(), [])

    def test_an_unreadable_database_stops_before_any_upgrade(self):
        done = self.run_transit("", STUB_SITE_RC="1")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.upgrades(), [])


if __name__ == "__main__":
    unittest.main()
