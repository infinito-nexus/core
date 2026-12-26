from __future__ import annotations

import http.client
import json
import socket
import tempfile
import threading
import unittest
import unittest.mock as mock
from http.server import ThreadingHTTPServer
from pathlib import Path

from provider import __main__ as entry

CONFIG = {
    "http_port": 0,
    "https_port": 0,
    "certificate": "/unused.crt",
    "key": "/unused.key",
    "linkedin": {
        "clients": {
            "simulator-linkedin": {
                "secret": "s",
                "name": "OpenPost",
                "redirect_uris": ["https://publish.example/cb"],
            }
        }
    },
}


class TestEntry(unittest.TestCase):
    def test_the_config_registers_its_clients(self) -> None:
        app = entry.application(CONFIG)
        client = app.clients["simulator-linkedin"]
        self.assertEqual(client.redirect_uris, ("https://publish.example/cb",))

    def _request(self, method: str, path: str) -> http.client.HTTPResponse:
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), entry.handler_for(entry.application(CONFIG))
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        connection = http.client.HTTPConnection(
            "127.0.0.1", server.server_address[1], timeout=5
        )
        self.addCleanup(connection.close)
        connection.request(method, path)
        return connection.getresponse()

    def test_the_http_handler_serves_the_app(self) -> None:
        answer = self._request("GET", "/__fake/health")
        self.assertEqual((answer.status, answer.read()), (200, b"ok"))

    def test_head_answers_like_get_without_a_body(self) -> None:
        get = self._request("GET", "/")
        head = self._request("HEAD", "/")
        self.assertEqual(head.status, 200)
        self.assertEqual(
            head.getheader("Content-Length"), get.getheader("Content-Length")
        )
        self.assertEqual(head.read(), b"")

    def test_health_fails_without_a_server(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "provider.json"
            path.write_text(json.dumps({**CONFIG, "http_port": 1}))
            self.assertEqual(entry.health(entry.load(str(path))), 1)


class TestServe(unittest.TestCase):
    def _addresses(self, config: dict) -> list[tuple[str, int]]:
        """Args:
            config: the provider configuration.

        Returns:
            The addresses one start binds.
        """
        with (
            mock.patch.object(entry, "Server") as server,
            mock.patch.object(entry.ssl, "SSLContext"),
            mock.patch.object(entry.threading, "Thread"),
        ):
            self.assertEqual(entry.serve(config), 0)
        return [call.args[0] for call in server.call_args_list]

    def test_both_ports_bind_the_configured_address(self) -> None:
        config = {**CONFIG, "http_port": 8080, "https_port": 443, "host": "::"}
        self.assertEqual(self._addresses(config), [("::", 8080), ("::", 443)])

    def test_without_an_address_both_ports_bind_every_ipv4_address(self) -> None:
        config = {**CONFIG, "http_port": 8080, "https_port": 443}
        self.assertEqual(self._addresses(config), [("", 8080), ("", 443)])


class TestServer(unittest.TestCase):
    def _serve(self, host: str) -> entry.Server:
        server = entry.Server((host, 0), entry.handler_for(entry.application(CONFIG)))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server

    def _status(self, host: str, port: int) -> int:
        connection = http.client.HTTPConnection(host, port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", "/__fake/health")
        return connection.getresponse().status

    def test_an_empty_address_serves_every_ipv4_address(self) -> None:
        server = self._serve("")
        host, port = server.server_address
        self.assertEqual(server.socket.family, socket.AF_INET)
        self.assertEqual(host, socket.inet_ntoa(bytes(4)))
        self.assertEqual(self._status("127.0.0.1", port), 200)

    def test_an_ipv6_address_serves_both_families(self) -> None:
        try:
            server = self._serve("::")
        except OSError as exc:
            raise unittest.SkipTest(f"no IPv6 socket here: {exc}") from exc
        self.assertEqual(
            server.socket.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY), 0
        )
        port = server.server_address[1]
        self.assertEqual(self._status("127.0.0.1", port), 200)
        try:
            ipv6 = self._status("::1", port)
        except OSError as exc:
            raise unittest.SkipTest(f"no IPv6 loopback here: {exc}") from exc
        self.assertEqual(ipv6, 200)


if __name__ == "__main__":
    unittest.main()
