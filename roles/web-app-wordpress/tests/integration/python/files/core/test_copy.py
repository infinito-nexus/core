from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

COPY_SCRIPT = PROJECT_ROOT / "roles/web-app-wordpress/files/shell/core/copy.sh"


def _sync(image: Path, volume: Path, script_filter) -> subprocess.CompletedProcess:
    script = read_text(str(COPY_SCRIPT))
    if script_filter:
        script = script_filter(script)
    return subprocess.run(
        ["sh", "-c", script, "_", str(image), str(volume)],
        capture_output=True,
        check=False,
    )


def _tree(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir


class TestTheVolumeCoreFollowsTheImagePin(unittest.TestCase):
    def _synced(self, script_filter) -> tuple[Path, int]:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        image, volume = tmp / "image", tmp / "volume"
        _tree(
            image,
            {
                "wp-includes/version.php": "7.2.1",
                "wp-admin/added.php": "added",
                "wp-content/plugins/akismet/akismet.php": "image",
                ".htaccess": "image",
            },
        )
        _tree(
            volume,
            {
                "wp-includes/version.php": "7.2",
                "wp-content/plugins/akismet/akismet.php": "site",
                "wp-content/uploads/upload.txt": "site",
                ".htaccess": "site",
                "wp-config.php": "site",
            },
        )
        return volume, _sync(image, volume, script_filter).returncode

    def test_the_copy_replaces_core_and_keeps_the_site_files(self):
        volume, returncode = self._synced(script_filter=None)
        self.assertEqual(returncode, 0)
        self.assertEqual(_read(volume / "wp-includes/version.php"), "7.2.1")
        self.assertEqual(_read(volume / "wp-admin/added.php"), "added")
        for kept in (
            "wp-content/plugins/akismet/akismet.php",
            "wp-content/uploads/upload.txt",
            ".htaccess",
            "wp-config.php",
        ):
            with self.subTest(kept=kept):
                self.assertEqual(_read(volume / kept), "site")

    def test_a_failed_copy_keeps_the_old_version_for_the_next_deploy(self):
        volume, returncode = self._synced(
            lambda script: script.replace('tar -C "$2"', 'tar -C "$2/missing"')
        )
        self.assertNotEqual(returncode, 0)
        self.assertEqual(_read(volume / "wp-includes/version.php"), "7.2")

    def test_a_failed_archive_keeps_the_old_version_for_the_next_deploy(self):
        volume, returncode = self._synced(
            lambda script: script.replace(
                '-cf "$archive" .', '-cf "$archive" ./missing'
            )
        )
        self.assertNotEqual(returncode, 0)
        self.assertEqual(_read(volume / "wp-includes/version.php"), "7.2")

    def test_a_version_copy_cut_short_keeps_the_old_version(self):
        volume, returncode = self._synced(
            lambda script: script.replace(
                'cp "$1/wp-includes/version.php" "$staged"',
                'head -c 1 "$1/wp-includes/version.php" > "$staged"; false',
            )
        )
        self.assertNotEqual(returncode, 0)
        self.assertEqual(_read(volume / "wp-includes/version.php"), "7.2")
        self.assertEqual(
            sorted((volume / "wp-includes").iterdir()),
            [volume / "wp-includes/version.php"],
        )

    def test_a_copy_without_the_wp_content_exclude_is_detected(self):
        volume, _ = self._synced(
            lambda script: script.replace(" --exclude=./wp-content", "")
        )
        self.assertEqual(
            _read(volume / "wp-content/plugins/akismet/akismet.php"), "image"
        )


class TestWhatTheCopyLeavesBehind(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        self.volume = self.root / "volume"
        _tree(self.root / "image", {"wp-includes/version.php": "7.2.1"})
        _tree(self.volume, {"wp-includes/version.php": "7.2"})

    def copy(self) -> None:
        done = subprocess.run(
            ["sh", str(COPY_SCRIPT), str(self.root / "image"), str(self.volume)],
            env={"PATH": os.environ["PATH"], "TMPDIR": str(self.scratch)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_folders_of_the_volume_keep_their_mode(self) -> None:
        for folder in (self.volume, self.volume / "wp-includes"):
            folder.chmod(0o700)
        self.copy()
        for folder in (self.volume, self.volume / "wp-includes"):
            with self.subTest(folder=folder.name):
                self.assertEqual(oct(folder.stat().st_mode & 0o777), "0o700")

    def test_the_archive_does_not_stay_in_the_temporary_folder(self) -> None:
        self.copy()
        self.assertEqual(list(self.scratch.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
