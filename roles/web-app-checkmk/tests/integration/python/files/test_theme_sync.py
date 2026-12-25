import base64
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-checkmk/files/shell/theme_sync.sh"
MARK = "infinito-design"
LOGO = b"\x89PNG\r\n\x1a\n\x00\xff" * 20 + b"\n"


class TestThemeSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.themes = Path(tmp.name) / "themes"
        self.root = self.themes / "corporate theme"
        self.marker = self.root / "theme.json"
        self.target = self.root / "images" / "logo.png"

    def sync(self, content, target):
        done = subprocess.run(
            [
                "sh",
                "-c",
                read_text(str(SCRIPT)),
                "theme_sync",
                str(target),
                str(self.root),
                str(self.marker),
                MARK,
            ],
            input=base64.b64encode(content).decode(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def install(self, author):
        self.target.parent.mkdir(parents=True)
        self.marker.write_text(f'{{"author": "{author}"}}', encoding="utf-8")
        self.target.write_bytes(b"installed")

    def content(self):
        return self.target.read_bytes()  # nocheck: cache-read tempdir

    def test_a_binary_file_arrives_unchanged_and_counts_as_one_change(self):
        self.assertEqual(self.sync(LOGO, target=self.target), "CHANGED")
        self.assertEqual(self.content(), LOGO)
        self.assertEqual(self.sync(LOGO, target=self.target), "")

    def test_the_theme_of_another_owner_is_neither_overwritten_nor_removed(self):
        self.install("the site administrator")
        for content in (LOGO, b""):
            with self.subTest(content=content):
                self.assertEqual(self.sync(content, target=self.target), "FOREIGN")
                self.assertEqual(self.content(), b"installed")

    def test_an_own_theme_is_updated(self):
        self.install(MARK)
        self.assertEqual(self.sync(LOGO, target=self.target), "CHANGED")
        self.assertEqual(self.content(), LOGO)

    def test_removing_the_last_files_removes_the_theme_and_nothing_above_it(self):
        self.install(MARK)
        self.assertEqual(self.sync(b"", target=self.target), "CHANGED")
        self.assertFalse(self.target.parent.exists())
        self.assertTrue(self.marker.is_file())
        self.assertEqual(self.sync(b"", target=self.marker), "CHANGED")
        self.assertFalse(self.root.exists())
        self.assertTrue(self.themes.is_dir())

    def test_removing_a_file_that_is_already_gone_is_no_change(self):
        self.assertEqual(self.sync(b"", target=self.target), "")


if __name__ == "__main__":
    unittest.main()
