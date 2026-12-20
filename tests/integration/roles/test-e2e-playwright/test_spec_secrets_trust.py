from __future__ import annotations

import importlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ._spec_secrets_process import MASKER, VALUE, exec_tool, fakes, install, make_run

OWN_UID = importlib.import_module(
    "tests.unit.python.roles.test-e2e-playwright.test_spec_secrets_trust"
).OWN_UID
scratch_text = fakes.scratch_text

TRUST_NAME = "example.test"
PLAY_ENV = {
    "CA_CONTAINER_ENABLED": "1",
    "CA_TRUST_CERT_HOST": "/etc/example.test/ca/root-ca.crt",
    "CA_TRUST_WRAPPER_HOST": "/usr/bin/ca-trust-wrapper",
    "CA_TRUST_NAME": TRUST_NAME,
    "HTTPS_PROXY": "http://203.0.113.9:3128",
    "http_proxy": "http://203.0.113.9:3128",
    "NODE_OPTIONS": "--require=/e2e/x.js",
}
DOCKER_ENV = {
    "DOCKER_CONFIG": "/etc/example.test/docker",
    "DOCKER_DEFAULT_PLATFORM": "linux/arm64",
    "DOCKER_API_VERSION": "1.43",
}
WRITE_ENV = (
    "import json, os, pathlib, sys; "
    "pathlib.Path(sys.argv[1]).write_text(json.dumps(sorted(os.environ)))"
)
INHERITING = ("stderr=piped, env=container_env())", "stderr=piped, env=None)")
NARROW = (
    '    "DOCKER_CONFIG",\n    "DOCKER_DEFAULT_PLATFORM",\n    "DOCKER_API_VERSION",\n',
    "",
)


def tool_env_seen(caller: dict[str, str], *replacements: tuple[str, str]) -> list:
    """Mask a run whose caller carries extra variables.

    Args:
        caller: the variables the masker's caller adds; a ``DOCKER_CONFIG``
            among them names a fresh dir of this user, which the masker
            trusts like root's.
        *replacements: changes to the masker, for a negative control.

    Returns:
        The names of ``caller`` the container tool's command saw.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        helper = install(root / "bin", root, OWN_UID, *replacements)
        docker = root.resolve() / "docker-config"
        docker.mkdir(mode=0o755)
        docker.chmod(0o755)
        if "DOCKER_CONFIG" in caller:
            caller = {**caller, "DOCKER_CONFIG": str(docker)}
        directory = make_run(helper, f"LONG_KEY={VALUE}\n")
        probe = root / "env.json"
        container, env = exec_tool(
            root, directory, [sys.executable, "-c", WRITE_ENV, str(probe)]
        )
        masker = [sys.executable, str(root / "bin" / MASKER.name), "mask"]
        subprocess.run(
            [*masker, str(directory), str(root / "reports"), "--", *container, "--"],
            capture_output=True,
            check=False,
            env={**env, **caller},
        )
        seen = json.loads(scratch_text(probe)) if probe.exists() else ["no run"]
        return sorted(set(seen) & {*caller, "no run"})


class TestSpecSecretsTrust(unittest.TestCase):
    def test_the_container_tool_gets_no_ca_or_proxy_variable(self) -> None:
        self.assertEqual(tool_env_seen(PLAY_ENV), [])

    def test_the_container_tool_keeps_the_docker_platform_and_config(self) -> None:
        self.assertEqual(tool_env_seen(DOCKER_ENV), sorted(DOCKER_ENV))


class TestSpecSecretsTrustNegativeControls(unittest.TestCase):
    def test_a_masker_that_hands_its_tool_the_play_env_is_caught(self) -> None:
        self.assertEqual(tool_env_seen(PLAY_ENV, INHERITING), sorted(PLAY_ENV))

    def test_a_masker_that_drops_the_docker_platform_is_caught(self) -> None:
        self.assertEqual(tool_env_seen(DOCKER_ENV, NARROW), [])


if __name__ == "__main__":
    unittest.main()
