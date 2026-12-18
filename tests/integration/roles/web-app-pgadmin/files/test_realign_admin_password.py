from __future__ import annotations

import importlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jinja2
from ansible.plugins.filter.core import b64encode as ansible_b64encode

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-pgadmin.files.test_realign_admin_password"
)
AWKWARD = _unit.AWKWARD
CONTAINER = _unit.CONTAINER
EMAIL = _unit.EMAIL
PASSWORD = _unit.PASSWORD
SCRIPT_PATH = _unit.SCRIPT_PATH
TASK_FILE = _unit.TASK_FILE
State = _unit.State
write_database = _unit.write_database


class TestTaskHandover(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.database = self.root / "pgadmin4.db"
        shim = self.root / "bin" / "container"
        shim.parent.mkdir()
        shim.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "arguments = sys.argv[1:]\n"
            f"command = arguments[arguments.index({CONTAINER!r}) + 2:]\n"
            "os.execv(sys.executable, [sys.executable, *command])\n",
            encoding="utf-8",
        )
        shim.chmod(0o755)
        tasks = load_yaml_any(str(TASK_FILE))
        self.task = next(task for task in tasks if "Realign" in task["name"])

    def render(self, source: str, password: str) -> str:
        environment = jinja2.Environment(
            autoescape=jinja2.select_autoescape(default_for_string=False),
            undefined=jinja2.StrictUndefined,
        )
        environment.filters["b64encode"] = ansible_b64encode
        return environment.from_string(source).render(
            PGADMIN_CONTAINER_ADDRESS=CONTAINER,
            PGADMIN_ADMIN_PASSWORD=password,
            lookup=lambda kind, path: read_text(str(SCRIPT_PATH)).rstrip(),
        )

    def run_task(self, password: str, stdin: str | None = None):
        shell = self.task["ansible.builtin.shell"]
        values = {
            "PGADMIN_ADMIN_EMAIL": EMAIL,
            "PGADMIN_SQLITE_PATH": str(self.database),
        }
        environment = {name: values[name] for name in self.task["environment"]}
        environment["PATH"] = f"{self.root / 'bin'}:/usr/bin:/bin"
        if stdin is None:
            stdin = self.render(shell["stdin"], password) + "\n"
        return subprocess.run(
            ["/bin/sh", "-c", self.render(shell["cmd"], password)],
            input=stdin.encode("utf-8"),
            capture_output=True,
            cwd=self.root,
            env=environment,
            timeout=120,
            check=False,
        )

    def test_any_password_round_trips_intact(self) -> None:
        write_database(self.database, [State(hashed_with=AWKWARD)])
        result = self.run_task(AWKWARD)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertIn(b"[UNCHANGED]", result.stdout)

    def test_no_fragment_of_the_password_reaches_the_output(self) -> None:
        write_database(self.database, [State(hashed_with="another-password")])
        result = self.run_task(AWKWARD)
        output = (result.stdout + result.stderr).decode("utf-8", "replace")
        for fragment in AWKWARD.splitlines():
            with self.subTest(fragment):
                self.assertNotIn(fragment, output)

    def test_a_missing_password_line_fails_with_a_clean_message(self) -> None:
        result = self.run_task(PASSWORD, stdin="")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr.decode().strip(),
            "[FAIL] no administrator password line arrived on stdin.",
        )


if __name__ == "__main__":
    unittest.main()
