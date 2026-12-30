import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-matomo/files/shell/upgrade_code.sh"
OWNER = f"{os.getuid()}:{os.getgid()}"
MARKER = ".release-upgrade.gitkeep"
RECORD = ".release-copy.gitkeep"


def _version_php(release: str) -> str:
    return (
        "<?php\n\nnamespace Piwik;\n\nfinal class Version\n{\n"
        f"    public const VERSION = '{release}';\n\n"
        "    public const MAJOR_VERSION = 5;\n}\n"
    )


def _content(path: Path) -> str:
    return path.read_text()  # nocheck: cache-read tempdir fixture the script rewrites


class TestUpgradeCode(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.release = root / "release"
        self.volume = root / "volume"
        self.release.mkdir()
        self.volume.mkdir()

    def _write(self, tree: Path, files: dict[str, str]) -> None:
        for name, content in files.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def _ship(self, release: str, files: dict[str, str]) -> None:
        self._write(self.release, {"core/Version.php": _version_php(release), **files})

    def _install(self, release: str, files: dict[str, str]) -> None:
        self._write(self.volume, {"core/Version.php": _version_php(release), **files})

    def _run(self, owner: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", "-s", "--", str(self.release), str(self.volume), owner],
            input=read_text(str(SCRIPT)),
            capture_output=True,
            text=True,
            check=False,
        )

    def _upgrade(self) -> subprocess.CompletedProcess[str]:
        result = self._run(OWNER)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_a_volume_on_the_shipped_release_is_left_alone(self) -> None:
        self._ship("5.14.0", {"core/Shipped.php": "new"})
        self._install("5.14.0", {"core/Local.php": "kept"})

        result = self._upgrade()

        self.assertEqual(result.stdout, "current 5.14.0\n")
        self.assertTrue((self.volume / "core/Local.php").is_file())
        self.assertFalse((self.volume / "core/Shipped.php").exists())

    def test_an_older_volume_gets_the_shipped_release(self) -> None:
        self._ship("5.14.0", {"core/Shipped.php": "new"})
        self._install("5.3.2", {})

        result = self._upgrade()

        self.assertEqual(result.stdout, "upgraded 5.3.2 5.14.0\n")
        self.assertIn("'5.14.0'", _content(self.volume / "core/Version.php"))
        self.assertEqual(_content(self.volume / "core/Shipped.php"), "new")

    def test_a_second_run_after_the_upgrade_changes_nothing(self) -> None:
        self._ship("5.14.0", {})
        self._install("5.3.2", {})
        self._upgrade()

        self.assertEqual(self._upgrade().stdout, "current 5.14.0\n")

    def test_a_path_the_release_cannot_replace_stops_the_upgrade_before_it_starts(
        self,
    ) -> None:
        self._ship("5.14.0", {"robots.txt": "new", "tests/README.md": "new"})
        self._install("5.3.2", {"robots.txt/note.txt": "a directory", "tests": "file"})

        result = self._run(OWNER)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("robots.txt is a directory", result.stderr)
        self.assertIn("tests is no directory", result.stderr)
        self.assertIn("'5.3.2'", _content(self.volume / "core/Version.php"))
        self.assertFalse((self.volume / MARKER).exists())
        (self.volume / "robots.txt/note.txt").unlink()
        (self.volume / "robots.txt").rmdir()
        (self.volume / "tests").unlink()
        self.assertEqual(self._upgrade().stdout, "upgraded 5.3.2 5.14.0\n")

    def test_dead_links_do_not_stop_the_upgrade(self) -> None:
        self._ship("5.14.0", {"robots.txt": "new"})
        self._install("5.3.2", {})
        for name in ("robots.txt", RECORD):
            (self.volume / name).symlink_to("gone")

        self.assertEqual(self._upgrade().stdout, "upgraded 5.3.2 5.14.0\n")
        self.assertEqual(_content(self.volume / "robots.txt"), "new")
        self.assertFalse((self.volume / RECORD).is_symlink())
        self.assertFalse((self.volume / "gone").exists())

    def test_an_upgrade_that_broke_off_after_the_copy_is_repeated(self) -> None:
        self._ship("5.14.0", {})
        self._install("5.3.2", {})
        self.assertNotEqual(self._run("no such owner").returncode, 0)

        self.assertEqual(self._upgrade().stdout, "upgraded 5.3.2 5.14.0\n")
        self.assertEqual(
            sorted(path.name for path in (self.volume / "core").iterdir()),
            ["Version.php"],
        )

    def test_a_return_to_the_old_image_after_a_cut_upgrade_restores_its_code(
        self,
    ) -> None:
        self._ship("5.14.0", {"core/New.php": "new", "vendor/autoload.php": "new"})
        self._install("5.3.2", {"vendor/autoload.php": "old"})
        self.assertNotEqual(self._run("no such owner").returncode, 0)
        (self.release / "core/New.php").unlink()
        self._ship("5.3.2", {"vendor/autoload.php": "old"})

        self.assertEqual(self._upgrade().stdout, "upgraded 5.3.2 5.3.2\n")
        self.assertFalse((self.volume / "core/New.php").exists())
        self.assertEqual(_content(self.volume / "vendor/autoload.php"), "old")
        self.assertEqual(self._upgrade().stdout, "current 5.3.2\n")

    def test_the_upgrade_keeps_the_site_configuration_and_user_files(self) -> None:
        self._ship(
            "5.14.0",
            {
                "config/global.ini.php": "release defaults",
                "misc/user/index.html": "release",
                "plugins/CoreHome/plugin.json": "{}",
            },
        )
        self._install(
            "5.3.2",
            {
                "config/global.ini.php": "old defaults",
                "config/config.ini.php": "[database]\nhost = db\n",
                "misc/user/logo.svg": "<svg/>",
                "plugins/MarketplacePlugin/plugin.json": "{}",
            },
        )

        self._upgrade()

        self.assertEqual(
            _content(self.volume / "config/config.ini.php"), "[database]\nhost = db\n"
        )
        self.assertEqual(
            _content(self.volume / "config/global.ini.php"), "release defaults"
        )
        self.assertEqual(_content(self.volume / "misc/user/logo.svg"), "<svg/>")
        self.assertTrue(
            (self.volume / "plugins/MarketplacePlugin/plugin.json").is_file()
        )

    def test_the_upgrade_removes_what_the_release_dropped_from_its_own_trees(
        self,
    ) -> None:
        self._ship(
            "5.14.0",
            {
                "core/Kept.php": "new",
                "vendor/autoload.php": "new",
                "plugins/CoreHome/plugin.json": "{}",
            },
        )
        dropped = [
            "core/Dropped.php",
            "libs/Dropped/Lib.php",
            "vendor/dropped/package/Lib.php",
            "node_modules/dropped/index.js",
            "plugins/CoreHome/templates/dropped.twig",
        ]
        self._install("5.3.2", dict.fromkeys(dropped, "old"))

        self._upgrade()

        for name in dropped:
            with self.subTest(name=name):
                self.assertFalse((self.volume / name).exists())
        self.assertFalse((self.volume / "vendor/dropped").exists())
        self.assertTrue((self.volume / "plugins/CoreHome/plugin.json").is_file())

    def test_a_volume_newer_than_the_image_is_refused(self) -> None:
        self._ship("5.3.2", {"core/Shipped.php": "old"})
        self._install("5.14.0", {})

        result = self._run(OWNER)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing", result.stderr)
        self.assertIn("'5.14.0'", _content(self.volume / "core/Version.php"))
        self.assertFalse((self.volume / "core/Shipped.php").exists())

    def test_a_core_that_links_out_of_the_volume_is_refused(self) -> None:
        self._ship("5.14.0", {})
        outside = self.volume.parent / "outside"
        self._write(outside, {"Version.php": _version_php("5.3.2"), "kept.txt": "kept"})
        (self.volume / "core").symlink_to(outside)

        self.assertNotEqual(self._run(OWNER).returncode, 0)
        self.assertEqual(_content(outside / "kept.txt"), "kept")
        self.assertIn("'5.3.2'", _content(outside / "Version.php"))

    def test_a_volume_without_a_release_fails(self) -> None:
        self._ship("5.14.0", {})

        result = self._run(OWNER)

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.volume / "core/Version.php").exists())


if __name__ == "__main__":
    unittest.main()
