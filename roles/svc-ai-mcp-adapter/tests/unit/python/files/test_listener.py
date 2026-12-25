from __future__ import annotations

import importlib.util
import ipaddress
import socket
import threading
import unittest
import unittest.mock as mock
import urllib.request
from http.server import BaseHTTPRequestHandler

from . import PROJECT_ROOT

MODULE_PATH = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python/listener.py"


def load():
    spec = importlib.util.spec_from_file_location("adapter_listener", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Ok(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_args):
        return


class TestServer(unittest.TestCase):
    def _serve(self, host):
        server = load().Server(host, 0, _Ok)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        return server

    def _status(self, url):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=5) as response:
            return response.status

    def test_an_ipv4_address_binds_an_ipv4_socket(self):
        server = self._serve("127.0.0.1")
        self.assertEqual(server.socket.family, socket.AF_INET)
        port = server.server_address[1]
        self.assertEqual(self._status(f"http://127.0.0.1:{port}/"), 204)

    def test_an_empty_address_binds_every_ipv4_address(self):
        server = self._serve("")
        self.assertEqual(server.socket.family, socket.AF_INET)
        self.assertEqual(server.server_address[0], str(ipaddress.IPv4Address(0)))
        port = server.server_address[1]
        self.assertEqual(self._status(f"http://127.0.0.1:{port}/"), 204)

    def test_an_ipv6_address_serves_both_families(self):
        try:
            server = self._serve("::")
        except OSError as exc:
            raise unittest.SkipTest(f"no IPv6 socket here: {exc}") from exc
        self.assertEqual(
            server.socket.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY), 0
        )
        port = server.server_address[1]
        self.assertEqual(self._status(f"http://127.0.0.1:{port}/"), 204)
        try:
            ipv6 = self._status(f"http://[::1]:{port}/")
        except OSError as exc:
            raise unittest.SkipTest(f"no IPv6 loopback here: {exc}") from exc
        self.assertEqual(ipv6, 204)


class TestServe(unittest.TestCase):
    def test_serve_binds_the_address_and_port_the_environment_names(self):
        module = load()
        env = {"ADAPTER_HOST": "::", "ADAPTER_PORT": "8080"}
        with (
            mock.patch.dict("os.environ", env),
            mock.patch.object(module, "Server") as server,
        ):
            module.serve(_Ok)
        server.assert_called_once_with("::", 8080, _Ok)
        server.return_value.serve_forever.assert_called_once_with()

    def test_serve_binds_every_ipv4_address_without_a_named_one(self):
        module = load()
        with (
            mock.patch.dict("os.environ", {"ADAPTER_PORT": "8080"}, clear=True),
            mock.patch.object(module, "Server") as server,
        ):
            module.serve(_Ok)
        server.assert_called_once_with("", 8080, _Ok)

    def test_serve_refuses_a_missing_port(self):
        module = load()
        with (
            mock.patch.dict("os.environ", {}, clear=True),
            mock.patch.object(module, "Server") as server,
            self.assertRaises(KeyError),
        ):
            module.serve(_Ok)
        server.assert_not_called()


if __name__ == "__main__":
    unittest.main()
