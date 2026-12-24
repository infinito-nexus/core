import base64
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-fider/files/shell/design-logo-object.sh"
CURL_STUB = Path(__file__).parent / "fixtures" / "curl.sh"
CREDENTIALS = "AKIDEXAMPLE:se/cr+et$HOME=="
LOGO = b"\x89PNG\r\n\x1a\n\x00\xff" * 20 + b"\n"


class TestDesignLogoObject(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        (bin_dir / "curl").symlink_to(CURL_STUB)
        self.object = self.dir / "object"
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "STUB_DIR": str(self.dir),
            "STUB_FAIL": "",
        }

    def run_script(self, action, body, credentials, **env):
        stdin = f"{credentials}\n{base64.encodebytes(body).decode()}"
        return subprocess.run(
            ["sh", str(SCRIPT), action, "https://s3.example/fider/logo", "eu-1"],
            input=stdin,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def say(self, action, body):
        done = self.run_script(action, body, CREDENTIALS)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def read(self, name):
        path = self.dir / name
        return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_a_new_logo_replaces_the_stored_one_and_is_not_uploaded_twice(self):
        self.object.write_bytes(b"former logo")
        self.assertEqual(self.say("put", LOGO), "CHANGED")
        self.assertEqual(self.object.read_bytes(), LOGO)  # nocheck: cache-read tempdir
        self.assertEqual(self.say("put", LOGO), "UNCHANGED")
        self.assertEqual(self.read("methods").split(), ["GET", "PUT", "GET"])

    def test_a_refused_write_fails_and_reports_no_change(self):
        for action, method in (("put", "PUT"), ("delete", "DELETE")):
            with self.subTest(action=action):
                self.object.write_bytes(b"former logo")
                done = self.run_script(action, LOGO, CREDENTIALS, STUB_FAIL=method)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")

    def test_the_logo_is_removed_once(self):
        self.object.write_bytes(LOGO)
        self.assertEqual(self.say("delete", body=b""), "REMOVED")
        self.assertFalse(self.object.exists())
        self.assertEqual(self.say("delete", body=b""), "ABSENT")

    def test_the_secret_key_reaches_curl_without_showing_in_the_process_list(self):
        for action in ("put", "delete"):
            with self.subTest(action=action):
                self.object.write_bytes(b"former logo")
                self.say(action, LOGO)
                self.assertIn(f'"{CREDENTIALS}"', self.read("config"))
                self.assertNotIn("se/cr+et", self.read("argv"))

    def test_without_credentials_the_storage_is_not_asked(self):
        self.assertNotEqual(self.run_script("put", LOGO, "").returncode, 0)
        self.assertFalse((self.dir / "methods").exists())


if __name__ == "__main__":
    unittest.main()
