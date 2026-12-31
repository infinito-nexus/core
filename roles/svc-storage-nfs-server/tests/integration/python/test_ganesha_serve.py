from __future__ import annotations

import os
import shlex
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_HANDLERS_MAIN, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-storage-nfs-server"
SERVE = "SVC_STORAGE_NFS_SERVER_GANESHA_SERVE"
FAKE = """#!/usr/bin/env bash
echo "$*" >> "$calls"
case "$1" in
    is-active) exit "$inactive" ;;
    show) if grep -q -E '^(re)?start ' "$calls"; then echo "$then"; else echo now; fi ;;
    start | restart) echo "job refused"; exit "$status" ;;
esac
"""


def _command(expression: str) -> list[str]:
    """
    Args:
        expression: the ``cmd`` of a task that calls the script.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["quote"] = shlex.quote
    role_vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    serve = env.from_string(role_vars[SERVE]).render(
        SVC_STORAGE_NFS_SERVER_SERVICE=role_vars["SVC_STORAGE_NFS_SERVER_SERVICE"],
        ansible_facts={"os_family": "Debian"},
        lookup=lambda _, seconds: seconds,
    )
    return shlex.split(env.from_string(expression).render({SERVE: serve}))


def _restart_command() -> list[str]:
    (handler,) = (
        handler
        for handler in load_yaml_any(str(ROLE / ROLE_FILE_HANDLERS_MAIN))
        if handler["listen"] == "restart-nfs-ganesha"
    )
    return _command(handler["ansible.builtin.script"]["cmd"])


def _start_command() -> list[str]:
    (task,) = (
        task
        for task in load_yaml_any(
            str(ROLE / "tasks" / "flavor" / "ganesha" / "main.yml")
        )
        if "ansible.builtin.script" in task
    )
    return _command(task["ansible.builtin.script"]["cmd"])


def _serve(
    command: list[str], *, status: int, inactive: int, then: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """
    Args:
        command: the script and its arguments as the role calls it.
        status: the exit status of ``systemctl start`` and ``restart``.
        inactive: the exit status of ``systemctl is-active``.
        then: the invocation of the unit after that job; before it is ``now``.

    Returns:
        The finished script, run while the port answers, and the arguments of
        every ``systemctl`` call.
    """
    script, unit, _, _, action = command
    with (
        tempfile.TemporaryDirectory() as work,
        socket.create_server(("127.0.0.1", 0)) as listener,
    ):
        calls = Path(work, "calls")
        for name in ("systemctl", "journalctl"):
            fake = Path(work, name)
            fake.write_text(FAKE, encoding="utf-8")
            fake.chmod(0o755)
        port = str(listener.getsockname()[1])
        result = subprocess.run(
            ["bash", str(ROLE / "files" / script), unit, port, "2", action],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            env={
                "PATH": work + os.pathsep + os.environ["PATH"],
                "calls": str(calls),
                "status": str(status),
                "inactive": str(inactive),
                "then": then,
            },
        )
        return result, read_text(str(calls)).splitlines()


class TestGaneshaServe(unittest.TestCase):
    def test_a_changed_configuration_restarts_a_running_server(self):
        result, calls = _serve(_restart_command(), status=0, inactive=0, then="next")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restart nfs-ganesha", calls)
        self.assertIn("CHANGED", result.stdout)

    def test_a_running_server_is_not_reported_as_changed(self):
        result, calls = _serve(_start_command(), status=0, inactive=0, then="now")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("restart nfs-ganesha", calls)
        self.assertNotIn("CHANGED", result.stdout)

    def test_a_refused_restart_fails_although_the_old_server_answers(self):
        result, _ = _serve(_restart_command(), status=1, inactive=0, then="now")
        self.assertEqual(result.returncode, 1)
        self.assertIn("job refused", result.stderr)

    def test_a_slow_start_that_systemd_repeats_is_accepted(self):
        for command in (_restart_command(), _start_command()):
            with self.subTest(command=command):
                result, _ = _serve(command, status=1, inactive=0, then="next")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_another_server_on_the_port_is_no_success(self):
        for status in (0, 1):
            with self.subTest(status=status):
                result, _ = _serve(
                    _start_command(), status=status, inactive=3, then="next"
                )
                self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
