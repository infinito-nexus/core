import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-joomla/files/shell/design_sync.sh"
FILE = "media/templates/site/logo of joomla.png"
SHIPPED = b"\x89PNG shipped\x00\n\n"
DESIGN = b"\x89PNG design\x00\xff\n\n"


class TestDesignSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "html"
        self.dest = self.root / FILE
        self.dest.parent.mkdir(parents=True)

    def sync(self, state, content):
        done = subprocess.run(
            ["sh", str(SCRIPT), state, str(self.root), FILE],
            input=content,
            capture_output=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode().strip()

    def content(self):
        return self.dest.read_bytes()  # nocheck: cache-read tempdir

    def test_the_design_arrives_once_and_the_web_server_can_read_it(self):
        self.assertEqual(self.sync("present", DESIGN), "CHANGED")
        self.assertEqual(self.content(), DESIGN)
        self.assertTrue(self.dest.stat().st_mode & stat.S_IROTH)
        self.assertEqual(self.sync("present", DESIGN), "")

    def test_the_shipped_file_comes_back_even_after_two_designs(self):
        self.dest.write_bytes(SHIPPED)
        self.sync("present", b"first design")
        self.sync("present", DESIGN)
        self.assertEqual(self.sync("absent", content=b""), "CHANGED")
        self.assertEqual(self.content(), SHIPPED)
        self.assertEqual(self.sync("absent", content=b""), "")
        self.assertEqual(self.content(), SHIPPED)

    def test_a_file_the_design_added_goes_with_it(self):
        self.sync("present", DESIGN)
        self.assertEqual(self.sync("absent", content=b""), "CHANGED")
        self.assertFalse(self.dest.exists())

    def test_a_shipped_file_equal_to_the_design_survives_its_removal(self):
        self.dest.write_bytes(DESIGN)
        self.sync("present", DESIGN)
        self.sync("absent", content=b"")
        self.assertTrue(self.dest.exists())
        self.assertEqual(self.content(), DESIGN)


if __name__ == "__main__":
    unittest.main()
