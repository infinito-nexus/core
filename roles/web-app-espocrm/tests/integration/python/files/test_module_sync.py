import base64
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-espocrm/files/shell/module_sync.sh"
APP_ROOT = "cd /var/www/html"
MODULE = "custom/Espo/Modules/InfinitoRbac"
FILES = {
    "Resources/module.json": b'{"order": 100}\n',
    "Hooks/User/Roles.php": b"<?php $name = 'it''s';\n",
}


def payload(files):
    return "".join(
        f"{path} {base64.b64encode(content).decode()}\n"
        for path, content in files.items()
    )


class TestModuleSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = Path(tmp.name)
        self.module = app / MODULE
        script = read_text(str(SCRIPT))
        self.assertIn(APP_ROOT, script)
        self.script = script.replace(APP_ROOT, f"cd '{app}'")

    def sync(self, stdin):
        return subprocess.run(
            ["sh", "-c", self.script, "module_sync", MODULE],
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )

    def installed(self):
        content = {}
        for path in self.module.rglob("*"):  # nocheck: project-walk tempdir
            if path.is_file():
                data = path.read_bytes()  # nocheck: cache-read tempdir
                content[path.relative_to(self.module).as_posix()] = data
        return content

    def test_the_module_is_installed_once_and_then_left_alone(self):
        done = self.sync(payload(FILES))
        self.assertEqual((done.returncode, done.stdout), (0, "CHANGED\n"), done.stderr)
        self.assertEqual(self.installed(), FILES)
        self.assertEqual(self.sync(payload(FILES)).stdout, "")

    def test_a_file_the_new_version_dropped_does_not_stay_behind(self):
        self.sync(payload({**FILES, "Hooks/User/Old.php": b"<?php\n"}))
        self.assertEqual(self.sync(payload(FILES)).stdout, "CHANGED\n")
        self.assertEqual(self.installed(), FILES)

    def test_a_damaged_payload_keeps_the_installed_module(self):
        self.sync(payload(FILES))
        done = self.sync("Resources/module.json eyJvcmRlciI6!\n")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.installed(), FILES)


if __name__ == "__main__":
    unittest.main()
