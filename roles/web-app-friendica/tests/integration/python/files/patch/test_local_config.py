import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from plugins.filter.sed import FilterModule
from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-friendica/files/shell/patch/local_config.sh"
CONFIG = """<?php
return [
	'database' => [
		'hostname' => '{hostname}',
		'username' => '{username}',
		'password' => '{password}',
		'database' => '{database}',
		'charset' => 'utf8mb4',
	],
	'config' => ['sitename' => 'Friends & Co', 'smtp_password' => 'mail secret',],
	'system' => [
		'url' => '{url}',
	],
];
"""
FORMER = {
    "hostname": "localhost:3306",
    "database": "former",
    "username": "former",
    "password": "former",
    "url": "http://localhost",
}
WANTED = {
    "hostname": "mariadb:3306",
    "database": "friendica",
    "username": "friendica",
    "password": r'a/b&c\1#d|e $HOME `id` "f"',
    "url": "https://friends.example/a#b&c",
}


def config(values):
    text = CONFIG
    for key, value in values.items():
        text = text.replace(f"{{{key}}}", value)
    return text


class TestLocalConfig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "local.config.php"
        self.config.write_text(config(FORMER), encoding="utf-8")
        self.env = dict(os.environ)
        for key, value in WANTED.items():
            delimiter = "#" if key == "url" else "/"
            self.env[f"PATCH_{key.upper()}"] = FilterModule.sed_escape(value, delimiter)

    def patch(self):
        return subprocess.run(
            ["sh", str(SCRIPT), str(self.config)],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def content(self):
        return self.config.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_the_connection_arrives_literally_and_the_rest_of_the_file_stays(self):
        done = self.patch()
        self.assertEqual((done.returncode, done.stdout), (0, "PATCHED\n"), done.stderr)
        self.assertEqual(self.content(), config(WANTED))

    def test_a_second_run_is_no_change(self):
        self.config.write_text(config(WANTED), encoding="utf-8")
        done = self.patch()
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)
        self.assertEqual(self.content(), config(WANTED))

    def test_a_missing_password_leaves_the_file_as_it_is(self):
        del self.env["PATCH_PASSWORD"]
        self.assertNotEqual(self.patch().returncode, 0)
        self.assertEqual(self.content(), config(FORMER))


if __name__ == "__main__":
    unittest.main()
