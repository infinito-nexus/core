import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-gitea/files/shell/theme/sync.sh"
THEME = ":root {\n  --font: \"It's $HOME\";\n  --sign: '\\e900 %s \\n';\n}\n"


class TestThemeSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.theme = Path(tmp.name) / "public assets" / "css" / "theme-design.css"

    def sync(self):
        done = subprocess.run(
            ["sh", "-c", read_text(str(SCRIPT)), "theme_sync", str(self.theme)],
            input=THEME,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def content(self):
        return self.theme.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_a_theme_arrives_literally_and_only_once(self):
        self.assertEqual(self.sync(), "CHANGED")
        self.assertEqual(self.content(), THEME)
        self.assertEqual(self.sync(), "")

    def test_a_theme_edited_in_the_container_is_put_back(self):
        self.theme.parent.mkdir(parents=True)
        self.theme.write_text(THEME.replace("}", "  color: red;\n}"), encoding="utf-8")
        self.assertEqual(self.sync(), "CHANGED")
        self.assertEqual(self.content(), THEME)


if __name__ == "__main__":
    unittest.main()
