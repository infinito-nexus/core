import importlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-keycloak.files.test_ensure_realm_user"
)
PASSWORDS = _unit.PASSWORDS
SCRIPT = _unit.SCRIPT
USER_ID = _unit.USER_ID
FIXTURES = Path(__file__).parent / "fixtures"


class TestEnsureRealmUser(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, fixture in (("container", "container.sh"), ("kcadm.sh", "kcadm.sh")):
            (self.root / name).symlink_to(FIXTURES / fixture)

    def _run(self, stdin: str) -> subprocess.CompletedProcess:
        env = {
            **os.environ,
            "PATH": f"{self.root}:{os.environ['PATH']}",
            "STUB_LOG": str(self.root),
            "STUB_USER_ID": USER_ID,
            "KEYCLOAK_EXEC_CONTAINER": "container exec -i keycloak",
            "KEYCLOAK_KCADM": str(self.root / "kcadm.sh"),
            "KEYCLOAK_REALM": "infinito",
            "KEYCLOAK_USERNAME": "alice",
            "KEYCLOAK_EMAIL": "alice@example.org",
            "KEYCLOAK_MANAGED_ATTRIBUTE": "infinito_managed",
            "KEYCLOAK_UIDNUMBER": "1001",
        }
        return subprocess.run(
            ["/bin/bash", str(SCRIPT)],
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )

    def _read(self, name: str) -> str:
        path = self.root / name
        return path.read_text()  # nocheck: cache-read  the stubs just wrote it

    def test_the_credential_reaches_kcadm_on_stdin_unchanged(self) -> None:
        for password in PASSWORDS:
            with self.subTest(password=password):
                (self.root / "argv").unlink(missing_ok=True)
                credential = json.dumps(
                    {"type": "password", "value": password, "temporary": False}
                )
                proc = self._run(credential + "\n")
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertEqual(
                    json.loads(self._read("credential"))["value"], password
                )

    def test_no_argv_carries_the_password(self) -> None:
        for password in PASSWORDS:
            with self.subTest(password=password):
                (self.root / "argv").unlink(missing_ok=True)
                credential = json.dumps(
                    {"type": "password", "value": password, "temporary": False}
                )
                self.assertEqual(0, self._run(credential + "\n").returncode)
                argv = self._read("argv")
                self.assertIn("reset-password", argv)
                self.assertNotIn("S3cr3t", argv)

    def test_an_empty_stdin_fails_naming_the_credential(self) -> None:
        proc = self._run("")
        self.assertNotEqual(0, proc.returncode)
        self.assertIn("missing the credential on stdin", proc.stderr)
        self.assertFalse((self.root / "argv").exists())


if __name__ == "__main__":
    unittest.main()
