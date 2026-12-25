# covers: utils/orchestrator/listener.py
from __future__ import annotations

import socket
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler

from utils.orchestrator.listener import Server, bearer


class TestBearer(unittest.TestCase):
    def test_a_bearer_header_gives_its_token(self) -> None:
        self.assertEqual("abc", bearer({"Authorization": "Bearer abc"}))

    def test_any_other_header_gives_nothing(self) -> None:
        self.assertEqual("", bearer({}))
        self.assertEqual("", bearer({"Authorization": "Basic abc"}))


class _Ok(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        return


class TestServer(unittest.TestCase):
    def _serve(self, host: str) -> Server:
        server = Server(host, 0, _Ok)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server

    def _status(self, url: str) -> int:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=5) as response:
            return response.status

    def test_an_empty_address_serves_every_ipv4_address(self) -> None:
        server = self._serve("")
        self.assertEqual(socket.AF_INET, server.socket.family)
        host, port = server.server_address
        self.assertEqual(socket.inet_ntoa(bytes(4)), host)
        self.assertEqual(204, self._status(f"http://127.0.0.1:{port}/"))

    def test_an_ipv6_address_serves_both_families(self) -> None:
        try:
            server = self._serve("::")
        except OSError as exc:
            raise unittest.SkipTest(f"no IPv6 socket here: {exc}") from exc
        self.assertEqual(
            0, server.socket.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY)
        )
        port = server.server_address[1]
        self.assertEqual(204, self._status(f"http://127.0.0.1:{port}/"))
        try:
            ipv6 = self._status(f"http://[::1]:{port}/")
        except OSError as exc:
            raise unittest.SkipTest(f"no IPv6 loopback here: {exc}") from exc
        self.assertEqual(204, ipv6)


if __name__ == "__main__":
    unittest.main()
