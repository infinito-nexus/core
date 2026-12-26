from __future__ import annotations

import hashlib
import json
import os
import re
import runpy
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from jinja2 import (
    ChainableUndefined,
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    select_autoescape,
)

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = "roles/web-app-erpnext"
SHARED_ENV = "roles/sys-svc-container/templates/env.j2"
FIXTURES = PROJECT_ROOT / ROLE / "tests/integration/python/fixtures"
COMMAND = re.compile(r"^ +(?:entrypoint|command): (\[.*\])$", re.MULTILINE)
DIGEST = re.compile(r'infinito_configurator_digest "([0-9a-f]{64})"')
BENCH_PYTHON = "/home/frappe/frappe-bench/env/bin/python "
STAND_INS = {
    "/usr/local/bin/entrypoint.sh": "_backend.py",
    "bench worker": "_bench.py worker",
}
PREFIX = "program: "
FORGED = 'signin result=ok way=password account="root" address="192.0.2.9"'
DOCKER_ENTRY_BYTES = 16384


class _Marker(ChainableUndefined):
    def __str__(self):
        return ""


def _environment() -> Environment:
    environment = Environment(
        loader=ChoiceLoader(
            [
                DictLoader(
                    {
                        "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
                        "roles/sys-svc-container/templates/base.yml.j2": "\n",
                        SHARED_ENV: "",
                    }
                ),
                FileSystemLoader(str(PROJECT_ROOT)),
            ]
        ),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=_Marker,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["hash"] = lambda value, algorithm: hashlib.new(
        algorithm, str(value).encode()
    ).hexdigest()
    environment.globals["lookup"] = lambda *args, **kwargs: ""
    return environment


class TestTheCommandsOfTheRole(unittest.TestCase):
    def setUp(self) -> None:
        self.bench = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = load_yaml_any(str(PROJECT_ROOT / ROLE / ROLE_FILE_VARS_MAIN))[
            "ERPNEXT_LOGIN_RBAC_APP"
        ]
        environment = _environment()
        self.compose = environment.get_template(
            f"{ROLE}/{ROLE_FILE_TEMPL_COMPOSE}"
        ).render(ERPNEXT_LOGIN_RBAC_APP=self.app)
        self.env = dict(
            line.split("=", 1)
            for line in environment.get_template(f"{ROLE}/templates/env.j2")
            .render()
            .splitlines()
            if "=" in line
        )
        sites = self.bench / "sites"
        sites.mkdir()
        (sites / "common_site_config.json").write_text(
            DIGEST.search(self.compose).group(1)
        )
        database = self.enterContext(socket.socket())
        database.bind(("localhost", 0))
        self.port = database.getsockname()[1]

    def _command(self, service: str) -> list[str]:
        """Args:
            service: a service of the compose file.

        Returns:
            Its command with the Python of the tests and the programs of the
            image replaced by the fixtures.
        """
        block = self.compose.partition(f"  {service}:\n")[2]
        command = load_yaml_str(COMMAND.search(block).group(1))
        command[-1] = command[-1].replace(BENCH_PYTHON, f"{sys.executable} ")
        for program, stand_in in STAND_INS.items():
            command[-1] = command[-1].replace(
                program, f"{sys.executable} {FIXTURES / stand_in}"
            )
        return command

    def _run(self, command: list[str], name: str) -> subprocess.CompletedProcess[str]:
        """Args:
            command: the command of a service.
            name: the text a visitor sends.

        Returns:
            The finished command with its two outputs.
        """
        return subprocess.run(
            command,
            cwd=self.bench,
            env={
                "PATH": os.environ["PATH"],
                "PYTHONPATH": str(PROJECT_ROOT / ROLE / "files/python" / self.app),
                "REFUSED_NAME": name,
                "DATABASE_PORT": str(self.port),
                **self.env,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def _lines(self, output: str) -> list[str]:
        """Args:
            output: the standard output of a service.

        Returns:
            Its lines without the prefix each of them carries.
        """
        lines = output.split("\n")
        self.assertEqual("", lines.pop())
        for line in lines:
            self.assertTrue(line.startswith(PREFIX), line[:80])
            self.assertLess(len(line.encode()) + 1, DOCKER_ENTRY_BYTES)
        return [line.removeprefix(PREFIX) for line in lines]

    def test_a_sign_in_line_is_the_only_one_without_the_prefix(self) -> None:
        result = self._run(self._command("backend"), "made-up")
        self.assertEqual("signin line\n", result.stderr)
        self._lines(result.stdout)

    def test_a_name_with_a_line_break_stays_on_the_line_of_the_program(self) -> None:
        for line_break in ("\n", "\r", "\r\n"):
            with self.subTest(line_break=line_break):
                name = f"eve{line_break}{FORGED}"
                result = self._run(self._command("backend"), name)
                self.assertEqual("signin line\n", result.stderr)
                self.assertNotIn("\r", result.stdout)
                lines = self._lines(result.stdout)
                self.assertTrue(any(line.endswith(FORGED) for line in lines), lines[:4])

    def test_a_filter_name_of_20000_characters_is_cut(self) -> None:
        for char in ("e", "\u00fc", "\x01"):
            with self.subTest(char=char):
                result = self._run(self._command("backend"), char * 20000 + FORGED)
                self.assertEqual("signin line\n", result.stderr)
                lines = self._lines(result.stdout)
                self.assertNotIn(FORGED, result.stdout)
                self.assertGreater(len(lines[0].encode()), 15000)

    def test_a_database_that_is_away_leaves_its_cause_and_the_exit_code(self) -> None:
        result = self._run(self._command("backend"), "made-up")
        self.assertEqual(1, result.returncode)
        cause = self._lines(result.stdout)[-1]
        self.assertTrue(cause.startswith("ConnectionRefusedError: "), cause)

    def test_the_backend_loads_a_logger_the_app_ships(self) -> None:
        self._run(self._command("backend"), "made-up")
        arguments = json.loads(read_text(str(self.bench / "arguments.json")))
        (target,) = (
            argument.partition("=")[2]
            for argument in arguments
            if argument.startswith("--logger-class=")
        )
        package, module, name = target.split(".")
        glogging = ModuleType("gunicorn.glogging")
        glogging.Logger = type("Logger", (), {})
        modules = {"gunicorn": ModuleType("gunicorn"), "gunicorn.glogging": glogging}
        with patch.dict(sys.modules, modules):
            shipped = runpy.run_path(
                str(
                    PROJECT_ROOT
                    / ROLE
                    / f"files/python/{package}/{package}/{module}.py"
                )
            )
        self.assertTrue(issubclass(shipped[name], glogging.Logger))

    def test_a_worker_names_no_job_and_marks_its_failure(self) -> None:
        for service in ("queue-short", "queue-long"):
            with self.subTest(service=service):
                result = self._run(self._command(service), f"eve\n{FORGED}")
                self.assertEqual((0, ""), (result.returncode, result.stderr))
                self.assertEqual(
                    ["Job failed: eve", FORGED], self._lines(result.stdout)
                )

    def test_the_signal_that_stops_a_container_reaches_the_program(self) -> None:
        program_output = (
            PROJECT_ROOT / ROLE / f"files/python/{self.app}/{self.app}"
        ) / "program_output.py"
        service = subprocess.Popen(
            [sys.executable, program_output, sys.executable, FIXTURES / "_stopped.py"],
            stdout=subprocess.PIPE,
            text=True,
        )
        with service:
            self.assertEqual(f"{PREFIX}ready\n", service.stdout.readline())
            service.send_signal(signal.SIGTERM)
            self.assertEqual(f"{PREFIX}stopped by SIGTERM\n", service.stdout.read())
        self.assertEqual(3, service.returncode)


if __name__ == "__main__":
    unittest.main()
