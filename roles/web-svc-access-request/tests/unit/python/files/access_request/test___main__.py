from __future__ import annotations

import importlib
import os
import socket
import sys
import threading
import unittest
import unittest.mock as mock
import urllib.request
from wsgiref.simple_server import make_server

from . import PROJECT_ROOT

_TOOLING = str(PROJECT_ROOT / "roles" / "web-svc-access-request" / "files" / "python")
if _TOOLING not in sys.path:
    sys.path.insert(0, _TOOLING)

entry = importlib.import_module("access_request.__main__")


def _application(_environ, start_response):
    start_response("204 No Content", [])
    return []


class TestMain(unittest.TestCase):
    def _call(self, environment: dict[str, str]) -> mock.MagicMock:
        """
        Args:
            environment: what the container's environment holds.

        Returns:
            The patched ``make_server`` after one start.
        """
        with (
            mock.patch.dict(os.environ, environment, clear=True),
            mock.patch.object(entry, "from_environment", return_value=_application),
            mock.patch.object(entry, "make_server") as make,
        ):
            entry.main()
        return make

    def test_the_service_listens_on_the_configured_port(self):
        make = self._call({"ACCESS_REQUEST_PORT": "8000"})

        make.assert_called_once_with("", 8000, _application, server_class=entry.Server)
        server = make.return_value.__enter__.return_value
        server.serve_forever.assert_called_once_with()

    def test_the_service_binds_the_configured_address(self):
        make = self._call({"ACCESS_REQUEST_HOST": "::", "ACCESS_REQUEST_PORT": "8000"})

        make.assert_called_once_with(
            "::", 8000, _application, server_class=entry.Server
        )

    def test_a_missing_port_stops_the_start(self):
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(entry, "make_server") as make,
            self.assertRaises(KeyError),
        ):
            entry.main()

        make.assert_not_called()


class TestServer(unittest.TestCase):
    def _serve(self, host: str):
        server = make_server(host, 0, _application, server_class=entry.Server)
        self.addCleanup(server.server_close)
        server.RequestHandlerClass = type(
            "Quiet",
            (server.RequestHandlerClass,),
            {"log_message": lambda *_args: None},
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server

    def _status(self, url: str) -> int:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=5) as response:
            return response.status

    def test_an_empty_address_serves_every_ipv4_address(self):
        server = self._serve("")

        self.assertEqual(socket.AF_INET, server.socket.family)
        host, port = server.server_address
        self.assertEqual(socket.inet_ntoa(bytes(4)), host)
        self.assertEqual(204, self._status(f"http://127.0.0.1:{port}/"))

    def test_an_ipv6_address_serves_both_families(self):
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
