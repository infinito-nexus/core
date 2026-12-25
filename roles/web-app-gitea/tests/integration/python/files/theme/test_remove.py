import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-gitea/files/shell/theme/remove.sh"


class TestThemeRemove(unittest.TestCase):
    def remove(self, theme):
        done = subprocess.run(
            ["sh", "-c", read_text(str(SCRIPT)), "theme_remove", str(theme)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_a_theme_is_removed_once_and_its_neighbour_stays(self):
        with tempfile.TemporaryDirectory() as tmp:
            theme = Path(tmp) / "theme design.css"
            neighbour = Path(tmp) / "theme"
            theme.touch()
            neighbour.touch()
            self.assertEqual(self.remove(theme), "CHANGED")
            self.assertFalse(theme.exists())
            self.assertTrue(neighbour.exists())
            self.assertEqual(self.remove(theme), "")


if __name__ == "__main__":
    unittest.main()
