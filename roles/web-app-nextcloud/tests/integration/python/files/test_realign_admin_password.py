# covers: roles/web-app-nextcloud/files/shell/realign_admin_password.sh
# covers: roles/web-app-nextcloud/tests/integration/python/fixtures/occ_container.sh
from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-nextcloud"
SCRIPT = ROLE / "files" / "shell" / "realign_admin_password.sh"
CONTAINER = ROLE / "tests/integration/python/fixtures/occ_container.sh"
NAME = "platformadmin"
PASSWORD = "the-declared-password"
MARK = hashlib.sha256(PASSWORD.encode()).hexdigest()
LOCAL = '{"user_id":"platformadmin","backend":"Database"}'
DIRECTORY = '{"user_id":"platformadmin","backend":"LDAP"}'


def _realign(
    info: str, add_exit: int = 0
) -> tuple[subprocess.CompletedProcess[str], list[str], str]:
    """Args:
        info: what ``occ user:info`` prints about the account; it fails when this
            is no JSON object.
        add_exit: the exit code of ``occ user:add``.

    Returns:
        The finished script, the occ calls that change an account, each with the
        password it received, and the marker the container holds afterwards.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "container").symlink_to(CONTAINER)
        (root / "info").write_text(info, encoding="utf-8")
        (root / "add_exit").write_text(str(add_exit), encoding="utf-8")
        (root / "calls").touch()
        (root / "marker").touch()
        done = subprocess.run(
            ["bash", str(SCRIPT), "nextcloud", "www-data", NAME, "occ"],
            input=PASSWORD,
            capture_output=True,
            text=True,
            env={
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "STUB_ROOT": str(root),
            },
            check=False,
        )
        calls = (root / "calls").read_text().splitlines()  # nocheck: cache-read tempdir
        marker = (root / "marker").read_text()  # nocheck: cache-read tempdir
    return done, calls, marker


class TestRealignAdminPassword(unittest.TestCase):
    def test_an_install_without_the_account_gets_it_as_administrator(self) -> None:
        done, calls, marker = _realign("user not found")

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("[CHANGED]", done.stdout)
        self.assertEqual(
            calls,
            [f"user:add --password-from-env --group=admin {NAME} with {PASSWORD}"],
        )
        self.assertEqual(marker, MARK)

    def test_a_refused_creation_fails_and_leaves_no_marker(self) -> None:
        done, _, marker = _realign("user not found", add_exit=1)

        self.assertEqual(done.returncode, 1)
        self.assertIn("[FAIL]", done.stderr)
        self.assertNotIn(PASSWORD, done.stderr)
        self.assertEqual(marker, "")

    def test_any_other_failure_of_the_lookup_creates_nobody(self) -> None:
        done, calls, _ = _realign("Nextcloud is in maintenance mode")

        self.assertEqual(done.returncode, 1)
        self.assertIn("maintenance mode", done.stderr)
        self.assertEqual(calls, [])

    def test_an_existing_local_account_is_reset(self) -> None:
        done, calls, marker = _realign(LOCAL)

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            calls, [f"user:resetpassword --password-from-env {NAME} with {PASSWORD}"]
        )
        self.assertEqual(marker, MARK)

    def test_an_account_of_the_directory_is_left_alone(self) -> None:
        done, calls, marker = _realign(DIRECTORY)

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("[UNCHANGED]", done.stdout)
        self.assertEqual((calls, marker), ([], ""))


if __name__ == "__main__":
    unittest.main()
