from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-openclaw.files.test.test_test"
)
PUBLISHED_KEY = _unit.PUBLISHED_KEY
SCRIPT = _unit.SCRIPT
published = _unit.published
FIXTURES = Path(__file__).parent / "fixtures"


class TestGatewayPortProbe(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("container", "curl"):
            (self.bin / name).symlink_to(FIXTURES / f"{name}.sh")
        shutil.copy(SCRIPT, self.root / "test.sh")
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FORGED_USER": "administrator",
            "GATEWAY_HOST": "127.0.0.1",
            "GATEWAY_PORT": "8090",
            "MCP_CLIENT_CONTAINER": "openclaw",
            "MCP_TEST_ENABLED": "false",
            "PROXY_SECRET_HEADER_PREFIX": "x-infinito-sso-proxy",
            "TRUSTED_PROXY_ENABLED": "true",
        }

    def _run(self, mode: str, healthz: str, invoke: str = "401"):
        self.env.update(
            {
                PUBLISHED_KEY: published(mode),
                "HEALTHZ_CODE": healthz,
                "INVOKE_CODE": invoke,
            }
        )
        return subprocess.run(
            ["bash", str(self.root / "test.sh")],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_swarm_passes_when_the_unpublished_port_does_not_answer(self) -> None:
        run = self._run("swarm", healthz="000")
        self.assertEqual(0, run.returncode, run.stdout + run.stderr)
        self.assertIn("the gateway port is not published", run.stdout)
        self.assertNotIn("a forged identity", run.stdout)

    def test_swarm_fails_when_the_gateway_port_answers(self) -> None:
        run = self._run("swarm", healthz="200")
        self.assertNotEqual(0, run.returncode, run.stdout)
        self.assertIn("swarm must not publish the gateway port", run.stderr)

    def test_compose_refuses_both_forged_identities(self) -> None:
        run = self._run("compose", healthz="200")
        self.assertEqual(0, run.returncode, run.stdout + run.stderr)
        self.assertEqual(2, run.stdout.count("a forged identity"), run.stdout)

    def test_compose_fails_when_the_published_port_does_not_answer(self) -> None:
        run = self._run("compose", healthz="000")
        self.assertNotEqual(0, run.returncode, run.stdout)
        self.assertIn("the published gateway port must answer /healthz", run.stderr)

    def test_compose_fails_when_a_forged_identity_gets_through(self) -> None:
        run = self._run("compose", healthz="200", invoke="200")
        self.assertNotEqual(0, run.returncode, run.stdout)
        self.assertIn("must be refused with HTTP 401, got 200", run.stderr)


if __name__ == "__main__":
    unittest.main()
