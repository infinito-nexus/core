from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

STEP = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "routine"
    / "04_verify_reachable.sh"
)
DOCKER_STUB = Path(__file__).parent / "fixtures" / "reachable_docker.sh"


def check(published: str, listening: str) -> tuple[int, str]:
    """
    Args:
        published: the ports of the service, one ``<port>/<protocol>`` per line.
        listening: the TCP ports that answer, one per line.

    Returns:
        The exit code and the whole output.
    """
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "docker").symlink_to(DOCKER_STUB)
        done = subprocess.run(
            ["bash", str(STEP)],
            cwd=PROJECT_ROOT,
            env={
                **os.environ,
                "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                "BASH_ENV": "",
                "SWARM_DRILL_ENV": "",
                "APP_ID": "web-svc-coturn",
                "MGR": "lab-mgr",
                "STUB_PORTS": published,
                "STUB_OPEN": listening,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout + done.stderr


class TestVerifyReachable(unittest.TestCase):
    def test_a_udp_port_is_not_asked_over_tcp(self) -> None:
        rc, output = check("3481/tcp\n3481/udp\n20000/udp\n", "3481")
        self.assertEqual(rc, 0, output)
        self.assertNotIn("20000", output)

    def test_a_tcp_port_that_does_not_answer_fails(self) -> None:
        rc, output = check("3481/tcp\n5351/tcp\n20000/udp\n", "3481")
        self.assertEqual(rc, 1, output)
        self.assertIn("FAIL manager port 5351/tcp", output)

    def test_a_service_without_a_tcp_port_is_skipped(self) -> None:
        for published in ("", "20000/udp\n"):
            with self.subTest(published):
                rc, output = check(published, "")
                self.assertEqual(rc, 0, output)
                self.assertIn("skipping", output)


if __name__ == "__main__":
    unittest.main()
