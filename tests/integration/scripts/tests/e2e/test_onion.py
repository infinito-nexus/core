from __future__ import annotations

import os
import socketserver
import subprocess
import threading
import unittest

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "tests" / "e2e" / "onion.sh"
USER_PASS = 2
HOST_UNREACHABLE = 4
ANSWER = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


class _Tor(socketserver.ThreadingTCPServer):
    """SOCKS proxy that builds one circuit per user name, as Tor does.

    Args:
        dead: how many of the first circuits never reach the onion.
    """

    daemon_threads = True

    def __init__(self, dead: int) -> None:
        super().__init__(("127.0.0.1", 0), _Circuit)
        self.dead = dead
        self.circuits: list[bytes] = []
        self.users: list[bytes] = []


class _Circuit(socketserver.StreamRequestHandler):
    def _field(self) -> bytes:
        return self.rfile.read(self.rfile.read(1)[0])

    def handle(self) -> None:
        self.rfile.read(1)
        user = b""
        if USER_PASS in self._field():
            self.wfile.write(bytes([5, USER_PASS]))
            self.rfile.read(1)
            user = self._field() + b":" + self._field()
            self.wfile.write(bytes([1, 0]))
        else:
            self.wfile.write(bytes([5, 0]))
        self.rfile.read(4)
        self._field()
        self.rfile.read(2)
        tor = self.server
        tor.users.append(user)
        if user not in tor.circuits:
            tor.circuits.append(user)
        dead = tor.circuits.index(user) < tor.dead
        reply = HOST_UNREACHABLE if dead else 0
        self.wfile.write(bytes([5, reply, 0, 1, 0, 0, 0, 0, 0, 0]))
        if not dead:
            self.rfile.readline()
            self.wfile.write(ANSWER)


class TestOnion(unittest.TestCase):
    def smoke(
        self, dead: int, tries: int
    ) -> tuple[subprocess.CompletedProcess[str], _Tor]:
        """Run the smoke test through a proxy whose first circuits are dead.

        Args:
            dead: how many circuits never reach the onion.
            tries: how often the script may try.

        Returns:
            The finished process and the proxy with every user name it saw.
        """
        tor = _Tor(dead)
        threading.Thread(target=tor.serve_forever, daemon=True).start()
        self.addCleanup(tor.server_close)
        self.addCleanup(tor.shutdown)
        socks = f"127.0.0.1:{tor.server_address[1]}"
        done = subprocess.run(
            ["bash", str(SCRIPT), "x.onion", socks, str(tries), "0"],
            env={k: v for k, v in os.environ.items() if k != "BASH_ENV"},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        return done, tor

    def test_the_third_circuit_answers_after_two_dead_ones(self) -> None:
        done, tor = self.smoke(dead=2, tries=5)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(tor.users), 3)
        self.assertRegex(
            done.stdout, r"(?m)^\[WAIT\] attempt 1/5 failed \(HTTP 000 .+SOCKS5.+\)"
        )
        self.assertRegex(
            done.stdout, r"(?m)^\[WAIT\] attempt 2/5 failed \(HTTP 000 .+SOCKS5.+\)"
        )
        self.assertIn("on attempt 3", done.stdout)

    def test_an_onion_that_never_answers_fails_after_the_last_try(self) -> None:
        done, tor = self.smoke(dead=99, tries=4)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(set(tor.users)), 4)
        self.assertIn("did not respond over Tor after 4 attempts", done.stderr)


if __name__ == "__main__":
    unittest.main()
