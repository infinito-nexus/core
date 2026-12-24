from __future__ import annotations

import importlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str

_unit = importlib.import_module(
    "roles.web-app-gitea.tests.unit.python.test_ldap_source"
)
SOURCE_NAME = _unit.role_vars()["GITEA_LDAP_SOURCE_NAME"]
FIXTURES = Path(__file__).parent / "fixtures/ldap"


def environment() -> Environment:
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["quote"] = shlex.quote
    return env


def task_running(command: str) -> dict:
    """
    Args:
        command: subcommand of ``gitea admin auth``.

    Returns:
        The task of tasks/setup/ldap.yml that runs it.
    """
    return next(
        task
        for task in load_yaml_str(read_text(str(_unit.SETUP_TASKS)))
        if f"gitea admin auth {command}" in task.get("shell", "")
    )


class TestLdapBindPassword(unittest.TestCase):
    def setUp(self) -> None:
        workdir = tempfile.TemporaryDirectory()
        self.addCleanup(workdir.cleanup)
        self.bin = Path(workdir.name)
        self.sources = self.bin / "sources.json"
        for name in ("container", "gitea"):
            launcher = self.bin / name
            launcher.write_text(
                f'#!/bin/sh\nexec {sys.executable} -S {FIXTURES / f"_{name}.py"} "$@"\n',
                encoding="utf-8",
            )
            launcher.chmod(0o755)

    def run_task(self, task: dict, variables: dict) -> list[str]:
        """Run the shell of ``task`` with its standard input, as Ansible does.

        Args:
            task: a shell task of the role.
            variables: what its templates read.

        Returns:
            The lines it prints.
        """
        env = environment()
        stdin = task["args"]["stdin"] if "args" in task else ""
        return subprocess.run(
            ["/bin/bash", "-c", env.from_string(task["shell"]).render(variables)],
            input=env.from_string(stdin).render(variables) + "\n",
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "GITEA_SOURCES": str(self.sources),
            },
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()

    def deploy(self, bind_password: str) -> None:
        """Look the source up, plan, then add or update it as tasks/setup/ldap.yml does.

        Args:
            bind_password: the bind credential of the directory.
        """
        variables = {
            "GITEA_USER": "git",
            "GITEA_LOCAL_CID": "gitea",
            "GITEA_LDAP_SOURCE_TYPE": _unit.role_vars()["GITEA_LDAP_SOURCE_TYPE"],
            "GITEA_LDAP_AUTH_ARGS": [f'--name "{SOURCE_NAME}"'],
            "LDAP": {"BIND_CREDENTIAL": bind_password},
        }
        ids = self.run_task(task_running("list"), variables)
        variables["ldap_source_plan"] = _unit.gitea_ldap_source_plan(ids, [])
        for command in ("add-ldap", "update-ldap"):
            task = task_running(command)
            if environment().compile_expression(task["when"])(**variables):
                self.run_task(task, variables)

    def stored(self) -> dict:
        return json.loads(
            self.sources.read_bytes()  # nocheck: cache-read tempdir state file
        )

    def test_a_changed_bind_password_reaches_the_source_that_exists(self) -> None:
        for name in ("LDAP", "LDAP (Example.Org)"):
            with self.subTest(name=name):
                self.sources.write_text(
                    json.dumps({"1": {"name": name, "bind_password": "old"}}),
                    encoding="utf-8",
                )

                self.deploy("new $pass'word\"")

                self.assertEqual(
                    {"1": {"name": SOURCE_NAME, "bind_password": "new $pass'word\""}},
                    self.stored(),
                )

    def test_a_fresh_instance_gets_the_bind_password(self) -> None:
        self.sources.write_text("{}", encoding="utf-8")

        self.deploy("first")

        self.assertEqual(
            {"1": {"name": SOURCE_NAME, "bind_password": "first"}}, self.stored()
        )


if __name__ == "__main__":
    unittest.main()
