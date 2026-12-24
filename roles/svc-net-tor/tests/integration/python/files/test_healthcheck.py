from __future__ import annotations

import os
import socket
import socketserver
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-net-tor/files/shell/healthcheck.sh"
CONTROL_PORT = "9051"
COOKIE = bytes(range(32))


class _Control(socketserver.StreamRequestHandler):
    def answer(self, *lines: str) -> None:
        self.wfile.write("".join(f"{line}\r\n" for line in lines).encode())

    def handle(self) -> None:
        for line in self.rfile:
            command, _, argument = line.decode().strip().partition(" ")
            if command == "AUTHENTICATE":
                if argument.lower() != COOKIE.hex():
                    self.answer("515 Authentication failed: Wrong length on cookie.")
                    return
                self.answer("250 OK")
            elif command == "GETINFO":
                self.answer(f"250-{argument}={self.server.circuit}", "250 OK")
            elif command == "QUIT":
                self.answer("250 closing connection")
                return


class TestTorHealthcheck(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "control_auth_cookie").write_bytes(COOKIE)

    def probe(self, port: int) -> int:
        source = read_text(str(SCRIPT))
        self.assertIn(CONTROL_PORT, source)
        script = self.root / SCRIPT.name
        script.write_text(source.replace(CONTROL_PORT, str(port)))
        return subprocess.run(
            ["bash", str(script), str(self.root)],
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
            timeout=20,
            check=False,
        ).returncode

    def probe_running_tor(self, circuit: int) -> int:
        """
        Args:
            circuit: what Tor answers for ``status/circuit-established``.

        Returns:
            The exit status of the health check.
        """
        with socketserver.TCPServer(("127.0.0.1", 0), _Control) as server:
            server.circuit = circuit
            thread = threading.Thread(target=server.serve_forever, args=(0.01,))
            thread.start()
            try:
                return self.probe(server.server_address[1])
            finally:
                server.shutdown()
                thread.join()

    def test_an_established_circuit_is_healthy(self) -> None:
        self.assertEqual(self.probe_running_tor(circuit=1), 0)

    def test_a_running_tor_without_a_circuit_is_unhealthy(self) -> None:
        self.assertNotEqual(self.probe_running_tor(circuit=0), 0)

    def test_a_tor_that_rejects_the_cookie_is_unhealthy(self) -> None:
        (self.root / "control_auth_cookie").write_bytes(COOKIE[::-1])
        self.assertNotEqual(self.probe_running_tor(circuit=1), 0)

    def test_a_stopped_tor_that_left_its_cookie_is_unhealthy(self) -> None:
        with socket.socket() as closed:
            closed.bind(("127.0.0.1", 0))
            self.assertNotEqual(self.probe(closed.getsockname()[1]), 0)


if __name__ == "__main__":
    unittest.main()
