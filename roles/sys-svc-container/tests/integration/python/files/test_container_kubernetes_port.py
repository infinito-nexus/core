# covers: roles/sys-svc-container/files/python/container_kubernetes_port.py roles/sys-svc-container/files/shell/container_kubernetes_port.sh roles/sys-svc-container/files/javascript/container_kubernetes_port.js

from __future__ import annotations

import http.client
import importlib.util
import json
import os
import select
import shutil
import socket
import subprocess
import sys
import threading
import unittest
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from utils import PROJECT_ROOT
from utils.cache.files import read_text

FILES = PROJECT_ROOT / "roles/sys-svc-container/files"
SOURCE = FILES / "python/container_kubernetes_port.py"
PROGRAMS = {
    "bash": ("-c", FILES / "shell/container_kubernetes_port.sh", "bash"),
    "node": ("-e", FILES / "javascript/container_kubernetes_port.js"),
}
HOST = "127.0.0.1"
MOMENT = 0.3
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

spec = importlib.util.spec_from_file_location("container_kubernetes_port", SOURCE)
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)


class _App(BaseHTTPRequestHandler):
    def answer(self) -> None:
        given = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if select.select([self.connection], [], [], MOMENT)[0]:
            return
        body = json.dumps(
            [self.command, self.path, self.headers["X-Given"], given.decode()]
        ).encode()
        self.send_response(201)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        pass


for name in METHODS:
    setattr(_App, f"do_{name}", _App.answer)


class TestRelay(unittest.TestCase):
    def _serve(self, handler: object) -> int:
        """
        Args:
            handler: what answers the requests until the test ends.

        Returns:
            The port it listens on.
        """
        server = ThreadingHTTPServer((HOST, 0), handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server.server_port

    def _ask(self, port: int, method: str, body: str = "") -> tuple[int, bytes]:
        """
        Args:
            port: the port of the relay.
            method: the method of the request.
            body: its body.

        Returns:
            The status and the body of the answer.
        """
        caller = http.client.HTTPConnection(HOST, port, timeout=30)
        self.addCleanup(caller.close)
        caller.request(method, "/a?b=1", body.encode() or None, {"X-Given": "é ü"})
        answer = caller.getresponse()
        return answer.status, answer.read()

    def test_every_method_reaches_the_port_with_its_body(self) -> None:
        app = self._serve(_App)
        for name, (option, path, *rest) in PROGRAMS.items():
            if not shutil.which(name):
                with self.subTest(program=name):
                    self.skipTest(f"{name} is required")
                continue
            connect = [name, option, read_text(str(path)), *rest, str(app)]
            relay = self._serve(partial(program.Relay, connect=connect))
            for method in METHODS:
                body = "" if method == "GET" else "grün\r\n\r\n" * 20000
                with self.subTest(program=name, method=method):
                    status, text = self._ask(relay, method, body)
                    self.assertEqual(status, 201)
                    self.assertEqual(json.loads(text), [method, "/a?b=1", "é ü", body])

    def test_a_port_without_an_answer_gives_a_bad_gateway(self) -> None:
        relay = self._serve(partial(program.Relay, connect=["false"]))
        self.assertEqual(self._ask(relay, "GET")[0], 502)


class TestAccount(unittest.TestCase):
    def _status(self, account: int) -> int:
        silent = partial(program.Relay, connect=["false"])
        relay = program.Server((HOST, 0), silent, account)
        self.addCleanup(relay.server_close)
        self.addCleanup(relay.shutdown)
        threading.Thread(target=relay.serve_forever, daemon=True).start()
        caller = http.client.HTTPConnection(HOST, relay.server_port, timeout=30)
        self.addCleanup(caller.close)
        caller.request("GET", "/")
        return caller.getresponse().status

    def test_only_a_call_of_the_own_account_gets_an_answer(self) -> None:
        self.assertEqual(self._status(os.getuid()), 502)
        with self.assertRaises(ConnectionError):
            self._status(os.getuid() + 1)

    def test_a_call_that_is_over_belongs_to_nobody(self) -> None:
        with socket.create_server((HOST, 0)) as listening:
            caller = socket.create_connection(listening.getsockname())
            taken, there = listening.accept()
            self.addCleanup(taken.close)
            self.assertEqual(
                program.owner_of(there, listening.getsockname()), os.getuid()
            )
            caller.close()
            self.assertIsNone(program.owner_of(there, listening.getsockname()))


class TestCommand(unittest.TestCase):
    def _run(self, *command: str) -> subprocess.CompletedProcess[str]:
        given = {"URL": f"http://{HOST}:4711/api", "OTHER": f"http://{HOST}:47110/"}
        return subprocess.run(
            [sys.executable, str(SOURCE), "a/b", "4711", "true", "--", *command],
            env={**os.environ, **given},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_only_the_address_of_the_port_names_the_relay(self) -> None:
        url, other = self._run("printenv", "URL", "OTHER").stdout.split()
        self.assertRegex(url, rf"^http://{HOST}:\d+/api$")
        self.assertNotIn(":4711/", url)
        self.assertEqual(other, f"http://{HOST}:47110/")

    @unittest.skipUnless(shutil.which("curl"), "curl is required")
    def test_the_command_itself_gets_an_answer(self) -> None:
        env = {"PATH": os.environ["PATH"], "http_proxy": f"http://{HOST}:4711"}
        ask = ["curl", "--silent", "--fail", "http://app.invalid/"]
        refused_by_the_port = 22
        self.assertEqual(program.run(["false"], "4711", ask, env), refused_by_the_port)

    def test_the_status_of_the_command_is_handed_on(self) -> None:
        self.assertEqual(
            [self._run(name).returncode for name in ("true", "false")], [0, 1]
        )


if __name__ == "__main__":
    unittest.main()
