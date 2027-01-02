import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles/web-app-shopware"
ADMIN_TASK = "✅ Ensure Shopware admin exists"
INIT = ROLE / "files/shell/init.sh"
FIXTURES = Path(__file__).parent / "fixtures"
SHELLS = tuple(shell for shell in ("/bin/sh", "/usr/bin/dash") if Path(shell).exists())
PASSWORDS = (
    "S3cr3t with space",
    "S3cr3t'single\"double",
    "S3cr3t$HOME$(id)`id`",
    "S3cr3t\\back\\slash",
)
LOCK = "S3cr3tL0ckValue"


def _file(path: str) -> str:
    """
    Args:
        path: absolute path of a role file

    Returns:
        the file content as Ansible's file lookup returns it
    """
    return read_text(path).rstrip("\n")


def _admin_task(password: str) -> tuple[str, str]:
    """
    Args:
        password: platform administrator password the inventory holds

    Returns:
        (shell command, stdin) of the admin task, rendered as Ansible hands them to /bin/sh
    """
    task = next(
        task
        for task in load_yaml_any(str(ROLE / "tasks/01_admin.yml"))
        if task["name"].startswith(ADMIN_TASK)
    )
    administrator = SimpleNamespace(
        username="administrator", email="administrator@example.org", password=password
    )
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["quote"] = shlex.quote
    variables = {
        "SHOPWARE_USER": "www-data",
        "SHOPWARE_ROOT": "/",
        "SHOPWARE_WEB_LOCAL_CID": "shopware-web",
        "DOMAIN_PRIMARY": "Example.ORG",
        "role_path": str(ROLE),
        "lookup": lambda kind, key: administrator if kind == "users" else _file(key),
    }
    body = task["ansible.builtin.shell"]
    return tuple(
        environment.from_string(text).render(**variables)
        for text in (body["cmd"], body["stdin"])
    )


class _Stubbed(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("container", "php", "id"):
            (self.root / name).symlink_to(FIXTURES / f"{name}.sh")
        self.env = {
            **os.environ,
            "PATH": f"{self.root}:{os.environ['PATH']}",
            "STUB_LOG": str(self.root),
            "STUB_LOCK": LOCK,
            "INIT_PHP_MEMORY_LIMIT": "512M",
        }

    def _read(self, name: str) -> str:
        return (
            self.root / name
        ).read_text()  # nocheck: cache-read  the stub just wrote it


class TestAdminPasswordStaysOffArgv(_Stubbed):
    def _run(self, shell: str, password: str) -> subprocess.CompletedProcess:
        (self.root / "argv").unlink(missing_ok=True)
        command, stdin = _admin_task(password)
        return subprocess.run(
            [shell, "-c", command],
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_no_process_argv_carries_the_password(self) -> None:
        for shell in SHELLS:
            for password in PASSWORDS:
                with self.subTest(shell=shell, password=password):
                    proc = self._run(shell, password)
                    self.assertEqual(0, proc.returncode, proc.stderr)
                    argv = self._read("argv")
                    self.assertIn("-e ADMIN_PASSWORD ", argv)
                    self.assertNotIn("S3cr3t", argv)

    def test_the_job_gets_the_password_from_its_environment(self) -> None:
        for shell in SHELLS:
            for password in PASSWORDS:
                with self.subTest(shell=shell, password=password):
                    proc = self._run(shell, password)
                    self.assertEqual(0, proc.returncode, proc.stderr)
                    self.assertEqual(
                        self._read("password").removesuffix("\n"), password
                    )
                    self.assertNotIn("S3cr3t", self._read("stdin"))


class TestInstallerAdminLockStaysOffArgv(_Stubbed):
    def _run(self, shell: str, script: Path, tables: int) -> str:
        """
        Args:
            shell: POSIX shell that sources the script
            script: init script to run
            tables: table count the stubbed database reports

        Returns:
            the argv of every stubbed php call, one per line
        """
        (self.root / "argv").unlink(missing_ok=True)
        (self.root / "lock").unlink(missing_ok=True)
        subprocess.run(
            [
                shell,
                "-c",
                'cd() { command cd "$STUB_LOG"; }; mkdir() { :; }; . "$0"',
                str(script),
            ],
            env={**self.env, "STUB_DB_TABLES": str(tables)},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        return self._read("argv")

    def _relocks(self, shell: str, script: Path) -> bool:
        """
        Args:
            shell: POSIX shell that sources the script
            script: init script to run against a shop that is already installed

        Returns:
            whether the run changed the admin password of that shop
        """
        return "user:change-password" in self._run(shell, script, tables=1)

    def test_the_lock_password_reaches_change_password_on_stdin_only(self) -> None:
        for shell in SHELLS:
            with self.subTest(shell=shell):
                argv = self._run(shell, INIT, tables=0)
                self.assertIn("bin/console user:change-password admin", argv)
                self.assertNotIn(LOCK, argv)
                self.assertEqual(self._read("lock"), LOCK + "\n")

    def test_an_installed_shop_keeps_its_admin_password(self) -> None:
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.assertFalse(self._relocks(shell, INIT))

    def test_the_check_rejects_a_lock_outside_the_first_install(self) -> None:
        source = read_text(str(INIT))
        gate = 'if [ "$FIRST_INSTALL" -eq 1 ]; then'
        self.assertIn(gate, source)
        mutant = self.root / "init-relocks.sh"
        mutant.write_text(source.replace(gate, "if true; then", 1))
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.assertTrue(self._relocks(shell, mutant))


if __name__ == "__main__":
    unittest.main()
