# covers: roles/web-svc-access-request/files/python/access_request/__main__.py roles/web-svc-access-request/tests/integration/python/fixtures/_stopped_while_answering.py
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

from utils import PROJECT_ROOT

SERVICE = PROJECT_ROOT / "roles/web-svc-access-request/files/python"
STOPPED = Path(__file__).parent / "fixtures/_stopped_while_answering.py"
PATIENCE = 20
GRACE = 10
ACCEPTED_AFTER = 1


def free_port() -> int:
    """
    Returns:
        A port of this host that nothing listens on.
    """
    with socket.create_server(("127.0.0.1", 0)) as probe:
        return probe.getsockname()[1]


def await_port(port: int) -> None:
    """
    Args:
        port: what the service listens on once it is up.
    """
    deadline = time.monotonic() + PATIENCE
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)
        else:
            return


class TestStop(unittest.TestCase):
    def setUp(self) -> None:
        self.port = free_port()
        self.service = subprocess.Popen(
            [sys.executable, str(STOPPED)],
            env={
                **os.environ,
                "PYTHONPATH": str(SERVICE),
                "ACCESS_REQUEST_PORT": str(self.port),
            },
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self.service.wait)
        self.addCleanup(self.service.kill)
        await_port(self.port)

    def test_it_answers_the_running_request_and_ends_in_order(self) -> None:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/", timeout=PATIENCE
        ) as answer:
            self.assertEqual(b"answered", answer.read())
        self.assertEqual(0, self.service.wait(PATIENCE))

    def test_a_silent_client_does_not_hold_up_the_stop(self) -> None:
        with socket.create_connection(("127.0.0.1", self.port)):
            time.sleep(ACCEPTED_AFTER)
            self.service.terminate()
            self.assertEqual(0, self.service.wait(GRACE))


if __name__ == "__main__":
    unittest.main()
