from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-opencloud/files/shell/theme_sync.sh"
THEME = '{"name": "50 % $HOME \\n `id`", "slogan": "former"}\n'


class TestThemeSync(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.themes = Path(scratch.name)
        self.theme = self.themes / "corporate"

    def sync(self, *file: str, content: str) -> subprocess.CompletedProcess[str]:
        """
        Args:
            file: the file below the theme folder to write; none removes the folder.
            content: what the file is to hold.
        """
        return subprocess.run(
            ["sh", "-c", read_text(str(SCRIPT)), "theme_sync", str(self.theme), *file],
            input=content,
            capture_output=True,
            check=False,
            text=True,
        )

    def held(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_a_theme_and_its_logo_are_written_whole_but_for_the_last_line_break(
        self,
    ) -> None:
        for file, content in (("theme.json", THEME), ("assets/logo.svg", "<svg/>")):
            with self.subTest(file=file):
                done = self.sync(file, content=content)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("CHANGED", done.stdout)
                self.assertEqual(
                    self.held(self.theme / file).rstrip("\n"), content.rstrip("\n")
                )

    def test_the_same_theme_again_reports_no_change(self) -> None:
        self.sync("theme.json", content=THEME)
        done = self.sync("theme.json", content=THEME)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "")

    def test_a_new_slogan_replaces_the_former_one(self) -> None:
        self.sync("theme.json", content=THEME)
        done = self.sync("theme.json", content=THEME.replace("former", "new"))
        self.assertIn("CHANGED", done.stdout, done.stderr)
        self.assertIn('"slogan": "new"', self.held(self.theme / "theme.json"))

    def test_a_theme_of_somebody_else_is_never_written_to(self) -> None:
        self.theme.mkdir()
        (self.theme / "theme.json").write_text("handmade", encoding="utf-8")
        done = self.sync("theme.json", content=THEME)
        self.assertEqual(self.held(self.theme / "theme.json"), "handmade")
        self.assertEqual(done.returncode, 3, done.stderr)

    def test_a_theme_of_somebody_else_is_never_removed(self) -> None:
        self.theme.mkdir()
        (self.theme / "theme.json").write_text("handmade", encoding="utf-8")
        done = self.sync(content="")
        self.assertTrue((self.theme / "theme.json").exists(), "a foreign theme is gone")
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_the_removal_takes_the_whole_theme_and_reports_it_once(self) -> None:
        neighbour = self.themes / "owncloud"
        neighbour.mkdir()
        self.sync("theme.json", content=THEME)
        self.sync("assets/logo.svg", content="<svg/>")
        first = self.sync(content="")
        self.assertEqual(list(self.themes.iterdir()), [neighbour], first.stderr)
        self.assertIn("CHANGED", first.stdout)
        second = self.sync(content="")
        self.assertEqual((second.returncode, second.stdout), (0, ""), second.stderr)


if __name__ == "__main__":
    unittest.main()
