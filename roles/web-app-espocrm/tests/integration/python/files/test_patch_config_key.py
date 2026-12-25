import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-espocrm/files/shell/patch_config_key.sh"
CONFIG = """<?php
return [
  'database' => [
    'host' => '{host}',
    'dbname' => 'espocrm',
    'user' => 'espocrm',
    'password' => '{password}',
  ],
  'passwordSalt' => 'keep-me',
];
"""


class TestPatchConfigKey(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config-internal.php"
        self.config.write_text(self.expected("db-old", "secret-old"), encoding="utf-8")

    def expected(self, host, password):
        return CONFIG.replace("{host}", host).replace("{password}", password)

    def patch(self, **env):
        return subprocess.run(
            ["sh"],
            input=read_text(str(SCRIPT)),
            env={"PATH": os.environ["PATH"], "CONFIG_FILE": str(self.config), **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def content(self):
        return self.config.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_only_the_named_key_is_rewritten(self):
        done = self.patch(CONFIG_KEY="password", CONFIG_VALUE="secret-new")
        self.assertEqual((done.returncode, done.stdout), (0, "CHANGED\n"), done.stderr)
        self.assertEqual(self.content(), self.expected("db-old", "secret-new"))

    def test_a_value_the_file_already_holds_is_no_change(self):
        done = self.patch(CONFIG_KEY="password", CONFIG_VALUE="secret-old")
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_characters_sed_gives_a_meaning_arrive_literally(self):
        password = 'a/b&c|d\\e$HOME `id` "f"'
        done = self.patch(CONFIG_KEY="password", CONFIG_VALUE=password)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.content(), self.expected("db-old", password))

    def test_a_missing_value_leaves_the_password_in_place(self):
        done = self.patch(CONFIG_KEY="password")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("CONFIG_VALUE is required", done.stderr)
        self.assertEqual(self.content(), self.expected("db-old", "secret-old"))


if __name__ == "__main__":
    unittest.main()
