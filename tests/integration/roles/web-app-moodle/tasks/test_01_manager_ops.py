import importlib
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-moodle.tasks.test_01_manager_ops"
)
ENTRY = _unit.ENTRY
FILES = _unit.FILES
INSTALL = _unit.INSTALL
TASKS = _unit.TASKS
FIXTURES = Path(__file__).parent / "fixtures"
SHELLS = tuple(shell for shell in ("/bin/sh", "/usr/bin/dash") if Path(shell).exists())
PASSWORDS = (
    "S3cr3t with space",
    "S3cr3t'single\"double",
    "S3cr3t$HOME$(id)`id`",
    "S3cr3t\\back\\slash",
)


def _install(password: str) -> tuple[str, str]:
    """
    Args:
        password: administrator password the inventory holds

    Returns:
        (shell command, stdin) of the install task, rendered as Ansible hands them to /bin/sh
    """
    task = next(
        task
        for task in load_yaml_any(str(TASKS / ENTRY))
        if task["name"].startswith(INSTALL)
    )
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["quote"] = shlex.quote
    variables = {
        "MOODLE_RUNTIME_USER": "www-data",
        "MOODLE_CONTAINER_ADDRESS": "moodle",
        "MOODLE_CLI_DIR": "/var/www/moodle/admin/cli",
        "MOODLE_ADMIN_USERNAME": "administrator",
        "MOODLE_ADMIN_EMAIL": "administrator@example.org",
        "MOODLE_ADMIN_PASSWORD": password,
        "MOODLE_SITE_TITLE": "Infinito Academy",
        "lookup": lambda kind, path: read_text(str(FILES / path)).rstrip("\n"),
    }
    return tuple(
        environment.from_string(text).render(**variables)
        for text in (task["shell"], task["args"]["stdin"])
    )


class TestInstallPasswordStaysOffArgv(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("container", "php"):
            (self.root / name).symlink_to(FIXTURES / f"{name}.sh")

    def _run(self, shell: str, password: str) -> subprocess.CompletedProcess:
        command, stdin = _install(password)
        return subprocess.run(
            [shell, "-c", command],
            env={
                **os.environ,
                "PATH": f"{self.root}:{os.environ['PATH']}",
                "STUB_LOG": str(self.root),
                "STUB_SECRET_ENV": "MOODLE_ADMIN_PASSWORD",
            },
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )

    def _read(self, name: str) -> str:
        return (
            self.root / name
        ).read_text()  # nocheck: cache-read  the stub just wrote it

    def test_no_process_argv_carries_the_password(self) -> None:
        for shell in SHELLS:
            for password in PASSWORDS:
                with self.subTest(shell=shell, password=password):
                    (self.root / "argv").unlink(missing_ok=True)
                    proc = self._run(shell, password)
                    self.assertEqual(0, proc.returncode, proc.stderr)
                    argv = self._read("argv")
                    self.assertIn("-e MOODLE_ADMIN_PASSWORD ", argv)
                    self.assertNotIn("S3cr3t", argv)

    def test_the_installer_gets_the_password_from_its_environment(self) -> None:
        for shell in SHELLS:
            for password in PASSWORDS:
                with self.subTest(shell=shell, password=password):
                    proc = self._run(shell, password)
                    self.assertEqual(0, proc.returncode, proc.stderr)
                    self.assertEqual(
                        self._read("password").removesuffix("\n"), password
                    )
                    self.assertNotIn("S3cr3t", self._read("stdin"))


if __name__ == "__main__":
    unittest.main()
