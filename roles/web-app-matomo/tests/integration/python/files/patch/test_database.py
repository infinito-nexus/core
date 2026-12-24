import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from plugins.filter.sed import FilterModule
from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-matomo/files/shell/patch/database.sh"
PASSWORD = r"a/b\1.*#d$HOME`id`"
FORMER = """; <?php exit; ?> DO NOT REMOVE THIS LINE
[database]
host = "former"
username = "former"
password = "former"
dbname = "former"
tables_prefix = "matomo_"

[General]
password_reset_hint = "ask the host"
"""
WANTED = f"""; <?php exit; ?> DO NOT REMOVE THIS LINE
[database]
host = mariadb
username = matomo
password = {PASSWORD}
dbname = matomo/live
tables_prefix = "matomo_"

[General]
password_reset_hint = "ask the host"
"""


class TestDatabase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config.ini.php"
        self.config.write_text(FORMER)

    def patch(self, password):
        done = subprocess.run(
            ["sh", str(SCRIPT), str(self.config)],
            input=FilterModule.sed_escape(password, "/"),
            env={
                **os.environ,
                "PATCH_HOST": "mariadb",
                "PATCH_NAME": FilterModule.sed_escape("matomo/live", "/"),
                "PATCH_USERNAME": "matomo",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout

    def content(self):
        return self.config.read_text()  # nocheck: cache-read tempdir

    def test_the_connection_arrives_literally_and_only_once(self):
        self.assertEqual(self.patch(PASSWORD), (0, "PATCHED\n"))
        self.assertEqual(self.content(), WANTED)
        self.assertEqual(self.patch(PASSWORD), (0, ""))
        self.assertEqual(self.content(), WANTED)

    def test_without_a_password_the_file_stays_as_it_is(self):
        self.assertNotEqual(self.patch(password="")[0], 0)
        self.assertEqual(self.content(), FORMER)


if __name__ == "__main__":
    unittest.main()
