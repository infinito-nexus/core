# covers: utils/openbao_client.py utils/tls/client.py
from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from utils.openbao_client import OpenBaoClient, OpenBaoError, Reference
from utils.tls.client import checked_origin, http_connection

ONION = "openbao.nodeaddressxyz.onion"
TOKEN = "s.task-token"
VALUE = "known-secret-value-4711"


class RecordingServer:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str, str, str]] = []
        recorded = self.requests

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                return None

            def _answer(self) -> None:
                recorded.append(
                    (
                        self.command,
                        self.path,
                        self.headers.get("Host", ""),
                        self.headers.get("X-Vault-Token", ""),
                    )
                )
                body = json.dumps({"data": {"data": {"private_key": VALUE}}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self._answer()

            def do_CONNECT(self) -> None:
                self._answer()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class TestCheckedOrigin(unittest.TestCase):
    def test_an_https_url_passes(self) -> None:
        parts = checked_origin("https://openbao.example.org/prefix")
        self.assertEqual(
            (parts.scheme, parts.hostname), ("https", "openbao.example.org")
        )

    def test_plain_http_passes_for_a_host_of_a_network_without_tls(self) -> None:
        for url in (
            f"http://{ONION}",
            f"http://{ONION.upper()}:8080",
            f"http://{ONION}./v1",
        ):
            with self.subTest(url=url):
                self.assertEqual(checked_origin(url).scheme, "http")

    def test_plain_http_is_refused_for_every_other_host(self) -> None:
        for url in (
            "http://openbao.example.org",
            "http://x.onion.example.org",
            "http://onion",
            "http://127.0.0.1:8200",
            f"http://user@{ONION}.example.org",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                checked_origin(url)

    def test_a_url_without_host_or_with_another_scheme_is_refused(self) -> None:
        for url in ("https://", "http://", f"ftp://{ONION}", ONION, ""):
            with self.subTest(url=url), self.assertRaises(ValueError):
                checked_origin(url)


class TestPlainHttpTransport(unittest.TestCase):
    def setUp(self) -> None:
        self.server = RecordingServer()
        self.addCleanup(self.server.close)

    def test_a_proxied_request_is_absolute_form_without_a_tunnel(self) -> None:
        connection = http_connection(ONION, None, 5, self.server.address)
        try:
            connection.request("GET", "/v1/sys/health")
            self.assertEqual(connection.getresponse().status, 200)
        finally:
            connection.close()
        self.assertEqual(
            self.server.requests,
            [("GET", f"http://{ONION}/v1/sys/health", ONION, "")],
        )

    def test_an_explicit_port_stays_in_the_absolute_target(self) -> None:
        connection = http_connection(ONION, 8080, 5, self.server.address)
        try:
            connection.request("GET", "/x")
            connection.getresponse().read()
        finally:
            connection.close()
        self.assertEqual(
            self.server.requests[0][1:3], (f"http://{ONION}:8080/x", f"{ONION}:8080")
        )

    def test_without_a_proxy_the_request_goes_to_the_server_in_origin_form(
        self,
    ) -> None:
        host, _, port = self.server.address.partition(":")
        connection = http_connection(host, int(port), 5, None)
        try:
            connection.request("GET", "/v1/sys/health")
            connection.getresponse().read()
        finally:
            connection.close()
        self.assertEqual(self.server.requests[0][:2], ("GET", "/v1/sys/health"))

    def test_the_openbao_client_reads_an_onion_origin_through_the_proxy(self) -> None:
        client = OpenBaoClient(
            f"http://{ONION}", None, TOKEN, proxy=self.server.address
        )
        value = client.read(Reference("tenant", "ws-a/ssh", "private_key"))
        self.assertEqual(value, VALUE)
        self.assertEqual(
            self.server.requests,
            [("GET", f"http://{ONION}/v1/tenant/data/ws-a/ssh", ONION, TOKEN)],
        )

    def test_the_openbao_client_refuses_plain_http_off_the_onion(self) -> None:
        for addr in ("http://openbao.example.org", "http://openbao.onion.example.org"):
            with self.subTest(addr=addr), self.assertRaises(OpenBaoError):
                OpenBaoClient(addr, None, TOKEN, proxy=self.server.address)
        self.assertEqual(self.server.requests, [])


if __name__ == "__main__":
    unittest.main()
