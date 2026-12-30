# covers: roles/svc-net-matterbridge/files/shell/create_account.sh
from __future__ import annotations

import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-net-matterbridge/files/shell/create_account.sh"


def created(stdin: str) -> subprocess.CompletedProcess[str]:
    """Run the script with ``echo`` in the place of mmctl.

    Args:
        stdin: what the deploy hands over as the password.
    """
    return subprocess.run(
        ["sh", str(SCRIPT), "echo", "bridge", "bridge@example.test"],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


class TestCreateAccount(unittest.TestCase):
    def test_the_account_gets_the_password_of_stdin(self) -> None:
        result = created("a b\\c\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--username bridge --email bridge@example.test", result.stdout)
        self.assertIn("--password a b\\c --email-verified", result.stdout)

    def test_no_account_is_made_without_a_password(self) -> None:
        for stdin in ("", "\n"):
            with self.subTest(stdin):
                result = created(stdin)

                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
