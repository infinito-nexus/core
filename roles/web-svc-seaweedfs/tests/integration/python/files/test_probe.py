from __future__ import annotations

import base64
import os
import subprocess
import unittest

from utils import PROJECT_ROOT

PROBE_DIR = PROJECT_ROOT / "roles/web-svc-seaweedfs" / "tests/e2e/cli"
SERVICE = "seaweedfs_seaweedfs"


def _b64(value: str) -> str:
    return base64.b64encode(value.encode()).decode()


SCRIPT_ENV = {
    "PATH": os.environ["PATH"],
    "SEAWEEDFS_TEST_CONTAINER": "cid1",
    "SEAWEEDFS_TEST_IS_STACK_HOST": "true",
    "SEAWEEDFS_TEST_BIND_HOST": "127.0.0.1",
    "SEAWEEDFS_TEST_REGION": "us-east-1",
    "SEAWEEDFS_TEST_FILER_PORT": "8888",
    "SEAWEEDFS_TEST_MASTER_PORT": "9333",
    "SEAWEEDFS_TEST_ADMIN_ACCESS_KEY_B64": _b64("ADMINKEY"),
    "SEAWEEDFS_TEST_ADMIN_SECRET_KEY_B64": _b64("adminsecret"),
    "SEAWEEDFS_TEST_PRIMARY_IS_PUBLIC": "false",
}


class TestTestScript(unittest.TestCase):
    def _run(self, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(PROBE_DIR / "test.sh")],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_compose_without_the_host_url_fails_with_its_name(self) -> None:
        done = self._run(SCRIPT_ENV)
        self.assertNotEqual(0, done.returncode)
        self.assertIn("SEAWEEDFS_TEST_LOCAL_URL", done.stderr)

    def test_swarm_without_the_loopback_url_fails_with_its_name(self) -> None:
        done = self._run({**SCRIPT_ENV, "SEAWEEDFS_TEST_SWARM_SERVICE": SERVICE})
        self.assertNotEqual(0, done.returncode)
        self.assertIn("SEAWEEDFS_TEST_LOOPBACK_URL", done.stderr)

    def test_a_pod_without_the_loopback_url_fails_with_its_name(self) -> None:
        done = self._run({**SCRIPT_ENV, "SEAWEEDFS_TEST_POD": "a-role/a-service"})
        self.assertNotEqual(0, done.returncode)
        self.assertIn("SEAWEEDFS_TEST_LOOPBACK_URL", done.stderr)


if __name__ == "__main__":
    unittest.main()
