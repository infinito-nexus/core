"""``ldap_log_owner.sh`` hands the LDAP log and the file cache to the web user."""

from __future__ import annotations

import os
import pwd
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles/web-app-snipe-it/files/shell/ldap_log_owner.sh"
).as_posix()
STUB = Path(__file__).with_name("fixtures") / "chown_stub.sh"
ME = pwd.getpwuid(os.geteuid()).pw_name
OTHER = next(entry.pw_name for entry in pwd.getpwall() if entry.pw_uid != os.geteuid())


class TestLdapLogOwner(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = self.tmp / "chown.calls"
        self.log = self.tmp / "ldap.log"
        self.cache = self.tmp / "cache"
        (self.tmp / "bin").mkdir()
        shutil.copy(STUB, self.tmp / "bin" / "chown")

    def _run(self, user: str, *, rc: int) -> tuple[int, str, list[str]]:
        result = subprocess.run(
            ["sh", SCRIPT, user, str(self.log), str(self.cache)],
            env={
                **os.environ,
                "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}",
                "CHOWN_CALLS": str(self.calls),
                "CHOWN_RC": str(rc),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = (
            self.calls.read_text().splitlines()  # nocheck: cache-read tempdir
            if self.calls.exists()
            else []
        )
        return result.returncode, result.stdout.strip(), calls

    def test_nothing_to_hand_over_reports_no_change(self) -> None:
        self.assertEqual(self._run(OTHER, rc=0), (0, "", []))

    def test_files_of_the_web_user_stay_as_they_are(self) -> None:
        self.log.touch()
        self.cache.mkdir()
        self.assertEqual(self._run(ME, rc=0), (0, "", []))

    def test_a_foreign_log_is_handed_over(self) -> None:
        self.log.touch()
        self.assertEqual(
            self._run(OTHER, rc=0), (0, "changed", [f"{OTHER} {self.log}"])
        )

    def test_a_foreign_cache_entry_is_handed_over(self) -> None:
        self.cache.mkdir()
        self.assertEqual(
            self._run(OTHER, rc=0), (0, "changed", [f"{OTHER} {self.cache}"])
        )

    def test_a_refused_change_of_owner_fails(self) -> None:
        self.log.touch()
        self.assertEqual(self._run(OTHER, rc=1)[:2], (1, ""))


if __name__ == "__main__":
    unittest.main()
