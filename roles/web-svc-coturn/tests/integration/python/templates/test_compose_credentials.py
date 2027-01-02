"""coturn starts with its realm and its credentials in every mode, or not at all."""

from __future__ import annotations

import importlib
import os
import shlex
import string
import subprocess
import unittest
from collections import defaultdict

from utils.cache.yaml import load_yaml_str

render = importlib.import_module(
    "roles.web-svc-coturn.tests.unit.python.templates.test_compose_addresses"
).render

ENV_FILE = {
    "COTURN_STATIC_AUTH_SECRET": "5ec4e7",
    "COTURN_USER_NAME": "consumer",
    "COTURN_USER_PASSWORD": 'a  $HOME *"b',
    "COTURN_REALM": "turn.example.org",
}


def evaluated(argument: str, env_file: dict[str, str]) -> str:
    """
    Args:
        argument: one word of the start line.
        env_file: the environment of the container.

    Returns:
        What the entrypoint of the image makes of it: a shell echoes the word.
    """
    return subprocess.run(
        ["/usr/bin/env", "bash", "-c", f"echo {argument}"],
        env={"PATH": os.environ["PATH"], **env_file},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.removesuffix("\n")


def started_with(mode: str, env_file: dict[str, str], *, user_auth: bool) -> list[str]:
    """
    Args:
        mode: ``DEPLOYMENT_MODE``.
        env_file: the values the container gets.
        user_auth: ``COTURN_USER_AUTH_ENABLED``.

    Returns:
        The program and its arguments. Only Compose fills in the values of the
        env file; Swarm leaves a blank.
    """
    known = defaultdict(str, env_file if mode == "compose" else {})
    rendered = render(mode=mode, COTURN_USER_AUTH_ENABLED=user_auth)
    command = load_yaml_str(rendered)["services"]["coturn"]["command"]
    return [
        evaluated(argument, env_file)
        for argument in shlex.split(string.Template(command).substitute(known))
    ]


class TestCredentialsReachTheServer(unittest.TestCase):
    def test_the_shared_secret_and_the_realm(self) -> None:
        for mode in ("compose", "swarm"):
            with self.subTest(mode=mode):
                program, *arguments = started_with(mode, ENV_FILE, user_auth=False)
                secret, realm = (
                    ENV_FILE["COTURN_STATIC_AUTH_SECRET"],
                    ENV_FILE["COTURN_REALM"],
                )
                self.assertTrue(program)
                self.assertIn(f"--static-auth-secret={secret}", arguments)
                self.assertIn(f"--realm={realm}", arguments)

    def test_a_password_with_signs_of_the_shell_arrives_whole(self) -> None:
        name, password = (
            ENV_FILE["COTURN_USER_NAME"],
            ENV_FILE["COTURN_USER_PASSWORD"],
        )
        for mode in ("compose", "swarm"):
            with self.subTest(mode=mode):
                program, *arguments = started_with(mode, ENV_FILE, user_auth=True)
                self.assertTrue(program)
                self.assertIn(f"--user={name}:{password}", arguments)


class TestNoServerWithoutCredentials(unittest.TestCase):
    def test_a_missing_or_empty_value_leaves_no_program_to_start(self) -> None:
        for name, user_auth in (
            ("COTURN_STATIC_AUTH_SECRET", False),
            ("COTURN_REALM", False),
            ("COTURN_USER_NAME", True),
            ("COTURN_USER_PASSWORD", True),
            ("COTURN_REALM", True),
        ):
            without = {key: value for key, value in ENV_FILE.items() if key != name}
            for env_file in (without, {**ENV_FILE, name: ""}):
                for mode in ("compose", "swarm"):
                    with self.subTest(name=name, mode=mode, env_file=env_file):
                        program, *_ = started_with(mode, env_file, user_auth=user_auth)
                        self.assertEqual(program, "")


if __name__ == "__main__":
    unittest.main()
