from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

FILES = PROJECT_ROOT / "roles/web-app-suitecrm/files/php"
FIXTURES = Path(__file__).parent / "fixtures"
PHP = shutil.which("php")


@unittest.skipUnless(PHP, "php is not installed")
class TestSigninLogHooks(unittest.TestCase):
    def setUp(self) -> None:
        self.app = Path(self.enterContext(tempfile.TemporaryDirectory()))
        legacy = self.app / "public/legacy"
        security = self.app / "extensions/Iam/backend/Security"
        for directory in (
            legacy / "include",
            legacy / "custom/modules/Users",
            security,
        ):
            directory.mkdir(parents=True)
        shutil.copy(FIXTURES / "entry_point.php", legacy / "include/entryPoint.php")
        shutil.copy(FILES / "iam/signin_log.php", security / "SigninLog.php")

    def _pipe(self, script: Path, **env: str) -> subprocess.CompletedProcess[str]:
        """
        Args:
            script: PHP file handed over on stdin, as the task of the role does.
            env: further variables of the process.

        Returns:
            The finished process.
        """
        return subprocess.run(
            [PHP],
            input=read_text(str(script)),
            env={
                "SUITECRM_APP_DIR": str(self.app),
                "SUITECRM_SIGNIN_LOG_FIELD_MAX_BYTES": "256",
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_the_registered_hooks_write_the_line_of_a_legacy_sign_in(self) -> None:
        registered = self._pipe(FILES / "signin_log_hooks.php")
        self.assertEqual(0, registered.returncode, registered.stderr)
        self.assertIn("[CHANGED]", registered.stdout)

        alice = 'signin result=failed way=legacy account="alice" address="203.0.113.7"'
        bruno = 'way=legacy account="bruno" address="203.0.113.7"'
        for method, lines in {
            "native": [alice, f"signin result=ok {bruno}"],
            "saml": [
                f"{alice} reason=method",
                f"signin result=failed {bruno} reason=method",
            ],
        }.items():
            with self.subTest(method=method):
                signed_in = self._pipe(FIXTURES / "sign_in.php", AUTH_TYPE=method)

                self.assertEqual(0, signed_in.returncode, signed_in.stdout)
                self.assertEqual(lines, signed_in.stderr.splitlines())

    def test_the_registered_hooks_let_the_calendar_follow_the_sign_in_method(
        self,
    ) -> None:
        self._pipe(FILES / "signin_log_hooks.php")
        refused = 'signin result=failed way=calendar account="alice" address="203.0.113.7" reason='
        for method, app, served, line in (
            ("native", "0", "calendar", ""),
            ("native", "1", "", f"{refused}factor"),
            ("ldap", "0", "", f"{refused}method"),
            ("saml", "0", "", f"{refused}method"),
        ):
            with self.subTest(method=method, app=app):
                asked = self._pipe(
                    FIXTURES / "calendar.php",
                    AUTH_TYPE=method,
                    ACCOUNTS_WITH_THE_APP=app,
                )

                self.assertEqual(served, asked.stdout)
                self.assertEqual(line, asked.stderr.strip())

    def test_a_registration_that_does_not_stay_ends_with_an_error(self) -> None:
        refused = self._pipe(FILES / "signin_log_hooks.php", READ_ONLY="1")

        self.assertEqual(1, refused.returncode)
        self.assertEqual("", refused.stdout)
        self.assertIn("[FAIL]", refused.stderr)


if __name__ == "__main__":
    unittest.main()
