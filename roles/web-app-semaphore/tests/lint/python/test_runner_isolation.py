from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text

SERVER_ENV = PROJECT_ROOT / "roles" / "web-app-semaphore" / "templates" / "env.j2"
SERVER_FORBIDDEN_KEYS = ("SEMAPHORE_RUNNER_REGISTRATION_TOKEN",)
GLOBAL_RUNNERS_DISABLED = "SEMAPHORE_DEFAULT_GLOBAL_RUNNERS_MODE=disable"


def server_runner_findings(env: str) -> list[str]:
    """Args:
    env: the server's ``templates/env.j2``.

    Returns:
        Every setting that would let a runner register itself or turn global
        runners off.
    """
    findings = [
        f"the server env sets {key}" for key in SERVER_FORBIDDEN_KEYS if key in env
    ]
    findings.extend(
        f"the server env sets {line}"
        for line in env.splitlines()
        if line.replace(" ", "") == GLOBAL_RUNNERS_DISABLED
    )
    return findings


class TestRunnerIsolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server_env = read_text(str(SERVER_ENV))

    def test_the_server_holds_no_registration_token(self):
        self.assertEqual(server_runner_findings(self.server_env), [])

    def test_negative_control_a_registration_token_is_reported(self):
        drifted = f"{self.server_env}SEMAPHORE_RUNNER_REGISTRATION_TOKEN=x\n"
        self.assertEqual(
            server_runner_findings(drifted),
            ["the server env sets SEMAPHORE_RUNNER_REGISTRATION_TOKEN"],
        )

    def test_negative_control_disabled_global_runners_are_reported(self):
        drifted = f"{self.server_env}{GLOBAL_RUNNERS_DISABLED}\n"
        self.assertEqual(
            server_runner_findings(drifted),
            [f"the server env sets {GLOBAL_RUNNERS_DISABLED}"],
        )


if __name__ == "__main__":
    unittest.main()
