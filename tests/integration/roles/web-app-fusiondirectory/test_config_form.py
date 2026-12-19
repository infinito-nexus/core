from __future__ import annotations

import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-fusiondirectory.test_config_form"
)
ENFORCED = _unit.ENFORCED
READ_CONFIG = _unit.READ_CONFIG
LDAPSEARCH_STUB = Path(__file__).parent / "fixtures" / "ldapsearch.sh"


def _read_config(
    attributes: str, *, ldif: str = "", exit_code: int = 0, args_attribute: str = ""
) -> subprocess.CompletedProcess:
    """Args:
        attributes: the value of FD_READ_ATTRIBUTES.
        ldif: what the ldapsearch stub prints.
        exit_code: the ldapsearch stub's exit code.
        args_attribute: when set, the stub also prints its arguments as the
            value of this attribute.

    Returns:
        The finished read.
    """
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "ldapsearch").symlink_to(LDAPSEARCH_STUB)
        env = {
            "PATH": f"{tmp}:{os.environ['PATH']}",
            "STUB_LDIF": ldif,
            "STUB_EXIT": str(exit_code),
            "STUB_ARGS_ATTRIBUTE": args_attribute,
            "FD_READ_ATTRIBUTES": attributes,
            "LDAP01_HOST": "ldap",
            "LDAP01_PORT": "389",
            "LDAP01_BASE_DN": "dc=example,dc=test",
            "LDAP01_ADMIN_DN": "cn=admin,dc=example,dc=test",
            "LDAP01_ADMIN_PASS": "bind-value-0",
        }
        return subprocess.run(
            ["bash", str(READ_CONFIG)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )


class TestConfigForm(unittest.TestCase):
    def test_the_read_prints_only_the_requested_attributes(self) -> None:
        ldif = (
            "dn: cn=config\nfdLoginMethod: LoginPost\n"
            "fdTheme: breezy\nfdHttpHeaderAuthHeaderName: X_REMOTE\n"
        )
        result = _read_config(" ".join(ENFORCED), ldif=ldif)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            "fdLoginMethod: LoginPost\nfdHttpHeaderAuthHeaderName: X_REMOTE\n",
            result.stdout,
        )

    def test_the_read_holds_nothing_before_the_bootstrap(self) -> None:
        result = _read_config(" ".join(ENFORCED), exit_code=32)
        self.assertEqual((0, ""), (result.returncode, result.stdout))

    def test_the_read_fails_on_any_other_ldap_error(self) -> None:
        result = _read_config(" ".join(ENFORCED), exit_code=49)
        self.assertEqual(49, result.returncode)

    def test_the_read_fails_when_the_attribute_match_itself_fails(self) -> None:
        result = _read_config("fdTheme[", ldif="fdTheme: breezy\n")
        self.assertEqual(2, result.returncode, result.stderr)

    def test_the_bind_password_never_reaches_the_arguments(self) -> None:
        result = _read_config(" ".join(ENFORCED), args_attribute="fdLoginMethod")
        self.assertNotIn("bind-value-0", result.stdout)
        self.assertIn("-y", result.stdout.split())


if __name__ == "__main__":
    unittest.main()
