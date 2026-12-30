# covers: roles/svc-db-rabbitmq/tasks/01_init.yml roles/svc-db-rabbitmq/vars/main.yml roles/svc-db-rabbitmq/tests/integration/python/tasks/fixtures/*.sh
from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/svc-db-rabbitmq"
FIXTURES = Path(__file__).parent / "fixtures"
SHELL = "ansible.builtin.shell"
PASSWORD = "S3cr3t $HOME 'quoted'"
VALUES = {
    "RABBITMQ_CONTAINER_ADDRESS": "svc-db-rabbitmq/rabbitmq",
    "rabbitmq_consumer_vhost": "an-app",
    "rabbitmq_consumer_username": "an-app",
    "rabbitmq_consumer_password": PASSWORD,
}


def _render(text: str, values: dict[str, str]) -> str:
    environment = Environment(undefined=StrictUndefined)  # noqa: S701  renders a shell command, no HTML
    environment.filters["quote"] = lambda value: shlex.quote(str(value))
    return environment.from_string(text).render(values)


def _steps() -> list[tuple[str, str]]:
    """
    Returns:
        The command and the input of every step that runs a shell, in order.
    """
    declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    values = {
        **VALUES,
        "RABBITMQ_EXEC_SHELL": _render(declared["RABBITMQ_EXEC_SHELL"], VALUES),
    }
    steps = []
    for task in load_yaml_any(str(ROLE / "tasks/01_init.yml")):
        given = task.get(SHELL)
        if given is None:
            continue
        call = given if isinstance(given, dict) else {"cmd": given}
        steps.append(
            (_render(call["cmd"], values), _render(call.get("stdin", ""), values))
        )
    return steps


class TestConsumerSetup(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        for place, name in (("host", "container"), ("image", "rabbitmqctl")):
            (self.folder / place).mkdir()
            (self.folder / place / name).symlink_to(FIXTURES / f"{name}.sh")

    def _run(self, command: str, given: str) -> tuple[int, str, str, str]:
        """
        Args:
            command: what the step hands to its shell.
            given: the input of the step.

        Returns:
            The exit code, what the wrapper and rabbitmqctl were called with, and
            what rabbitmqctl read.
        """
        logs = [self.folder / name for name in ("wrapper", "arguments", "input")]
        for log in logs:
            log.write_text("")
        system = os.environ["PATH"]
        done = subprocess.run(
            ["/bin/sh", "-c", command],
            input=f"{given}\n" if given else "",
            env={
                "PATH": f"{self.folder / 'host'}:{system}",
                "IMAGE_PATH": f"{self.folder / 'image'}:{system}",
                "LOGIN_PATH": system,
                "STUB_LOG": str(self.folder),
            },
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
        written = [log.read_text() for log in logs]  # nocheck: cache-read
        return (done.returncode, *written)

    def test_every_step_reaches_rabbitmqctl(self) -> None:
        steps = _steps()
        self.assertTrue(steps)
        for command, given in steps:
            with self.subTest(command=command):
                code, _wrapper, arguments, _read = self._run(command, given)
                self.assertEqual(0, code)
                self.assertTrue(arguments)

    def test_the_password_arrives_on_the_input_only(self) -> None:
        with_password = [step for step in _steps() if step[1]]
        self.assertTrue(with_password)
        for command, given in with_password:
            with self.subTest(command=command):
                _code, wrapper, arguments, read = self._run(command, given)
                self.assertEqual(f"{PASSWORD}\n", read)
                self.assertNotIn(PASSWORD, wrapper + arguments)


if __name__ == "__main__":
    unittest.main()
