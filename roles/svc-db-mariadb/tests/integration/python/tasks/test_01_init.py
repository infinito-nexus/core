import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

_lint = importlib.import_module(
    "roles.svc-db-mariadb.tests.lint.python.tasks.test_01_init"
)
_root_logins = _lint._root_logins

SHELLS = tuple(shell for shell in ("/bin/sh", "/usr/bin/dash") if Path(shell).exists())
PASSWORDS = (
    "S3cr3t with space",
    "S3cr3t'single\"double",
    "S3cr3t$HOME$(id)`id`",
    "S3cr3t\\back\\slash",
    "S3cr3t trailing  ",
)
SQL = "SELECT 1;\n"

FIXTURES = Path(__file__).parent / "fixtures"
STUBS = {
    "container": FIXTURES / "container.sh",
    "mariadb": FIXTURES / "mariadb.sh",
}


class TestRootPasswordStaysInTheContainer(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, fixture in STUBS.items():
            (self.root / name).symlink_to(fixture)

    def _run(
        self, shell: str, command: str, password: str
    ) -> subprocess.CompletedProcess:
        for log in ("argv", "password", "sql"):
            (self.root / log).unlink(missing_ok=True)
        return subprocess.run(
            [shell, "-c", command],
            env={
                **os.environ,
                "PATH": f"{self.root}:{os.environ['PATH']}",
                "STUB_LOG": str(self.root),
                "MARIADB_ROOT_PASSWORD": password,
            },
            input=SQL,
            capture_output=True,
            text=True,
            check=False,
        )

    def _read(self, name: str) -> str:
        path = self.root / name
        return path.read_text()  # nocheck: cache-read  the stub just wrote it

    def test_mariadb_gets_the_container_password_and_the_sql(self) -> None:
        for label, command in _root_logins().items():
            for shell in SHELLS:
                for password in PASSWORDS:
                    with self.subTest(task=label, shell=shell, password=password):
                        proc = self._run(shell, command, password)
                        self.assertEqual(0, proc.returncode, proc.stderr)
                        self.assertEqual(self._read("password"), password)
                        self.assertEqual(self._read("sql"), SQL)

    def test_no_argv_carries_the_password(self) -> None:
        for label, command in _root_logins().items():
            with self.subTest(task=label):
                self.assertEqual(
                    0, self._run(SHELLS[0], command, PASSWORDS[2]).returncode
                )
                argv = self._read("argv")
                self.assertIn("-uroot", argv)
                self.assertNotIn("S3cr3t", argv)


if __name__ == "__main__":
    unittest.main()
