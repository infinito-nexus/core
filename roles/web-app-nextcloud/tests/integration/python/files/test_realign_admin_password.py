from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-nextcloud/files/shell/realign_admin_password.sh"
FIXTURES = Path(__file__).parent / "fixtures"
MARKER = "/var/www/html/config/.admin_password_sha256"
DECLARED = "correct horse"


class TestRealignAdminPassword(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        (self.scratch / "bin").mkdir()
        (self.scratch / "bin/container").symlink_to(FIXTURES / "exec_in_place.sh")
        (self.scratch / "bin/php").symlink_to(FIXTURES / "occ.sh")
        self.config = self.scratch / "config"
        self.config.mkdir()
        source = read_text(str(SCRIPT))
        self.assertIn(MARKER, source)
        self.script = self.scratch / SCRIPT.name
        self.script.write_text(
            source.replace(MARKER, str(self.config / "marker")), encoding="utf-8"
        )
        self.place_account_in("Database")

    def place_account_in(self, backend: str) -> None:
        self.write(
            "info",
            json.dumps(
                {"user_id": "admin", "enabled": True, "backend": backend},
                separators=(",", ":"),
            ),
        )

    def write(self, name: str, text: str) -> None:
        (self.scratch / name).write_text(text, encoding="utf-8")

    def text(self, name: str) -> str:
        path = self.scratch / name
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def realign(self, stdin: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script), "nextcloud", "www-data", "admin", "/srv/occ"],
            input=stdin,
            capture_output=True,
            check=False,
            env={
                "PATH": f"{self.scratch / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "STUB_DIR": str(self.scratch),
            },
            text=True,
        )

    def test_a_password_with_blanks_quotes_and_dollars_arrives_unchanged(self) -> None:
        declared = " a\"b'c $HOME `id` \\n "
        for ending in ("", "\n"):
            with self.subTest(ending=ending):
                (self.config / "marker").unlink(missing_ok=True)
                done = self.realign(declared + ending)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("[CHANGED]", done.stdout)
                self.assertEqual(self.text("password.admin"), declared)

    def test_a_password_that_is_already_set_is_not_set_again(self) -> None:
        for declared in ("the former one", DECLARED):
            self.assertIn("[CHANGED]", self.realign(declared).stdout)
        (self.scratch / "password.admin").unlink()
        done = self.realign(DECLARED)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("[UNCHANGED]", done.stdout)
        self.assertEqual(self.text("password.admin"), "", "the password was reset")

    def test_an_empty_password_never_reaches_the_container(self) -> None:
        for stdin in ("", "\n"):
            with self.subTest(stdin=stdin):
                done = self.realign(stdin)
                self.assertEqual(self.text("calls"), "")
                self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_an_account_of_another_backend_is_left_to_that_backend(self) -> None:
        self.place_account_in("user_oidc")
        done = self.realign(DECLARED)
        self.assertEqual(self.text("password.admin"), "", "occ reset a foreign account")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("[CHANGED]", done.stdout)

    def test_the_password_is_set_once_the_account_moves_to_the_database(self) -> None:
        self.place_account_in("user_oidc")
        self.realign(DECLARED)
        self.place_account_in("Database")
        self.assertIn("[CHANGED]", self.realign(DECLARED).stdout)
        self.assertEqual(self.text("password.admin"), DECLARED)

    def test_an_answer_that_names_no_backend_fails(self) -> None:
        self.write("info", "Nextcloud is in maintenance mode, no apps are loaded")
        done = self.realign(DECLARED)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("maintenance mode", done.stderr)

    def test_a_refused_password_is_tried_again_by_the_next_run(self) -> None:
        self.write("refusal", "Password needs to be at least 10 characters long")
        refused = self.realign(DECLARED)
        self.assertNotEqual(refused.returncode, 0, refused.stdout)
        self.assertIn("at least 10 characters", refused.stderr)
        (self.scratch / "refusal").unlink()
        self.assertIn("[CHANGED]", self.realign(DECLARED).stdout)
        self.assertEqual(self.text("password.admin"), DECLARED)

    def test_a_marker_that_cannot_be_kept_fails_the_run(self) -> None:
        self.config.rmdir()
        done = self.realign(DECLARED)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertNotIn("[CHANGED]", done.stdout)

    def test_the_password_stays_out_of_every_argument(self) -> None:
        self.realign("c0rrecthorse")
        self.assertEqual(self.text("password.admin"), "c0rrecthorse")
        self.assertNotIn("c0rrecthorse", self.text("calls"))


if __name__ == "__main__":
    unittest.main()
