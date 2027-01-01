from __future__ import annotations

import socket
import unittest
import urllib.error
import urllib.request

from infinito_elector_src.server import REQUEST_TIMEOUT_S, serve


class TestWriterEndpoint(unittest.TestCase):
    def setUp(self) -> None:
        self.state = {"writer": False}
        self.server = serve(lambda: self.state["writer"], "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _status(self, path: str) -> int:
        try:
            with urllib.request.urlopen(self.base + path, timeout=2) as response:  # noqa: S310 - fixed http URL to the local test server
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    def test_503_while_not_writer(self) -> None:
        self.assertEqual(self._status("/writer"), 503)

    def test_200_while_writer(self) -> None:
        self.state["writer"] = True
        self.assertEqual(self._status("/writer"), 200)

    def test_unknown_path_is_404(self) -> None:
        self.assertEqual(self._status("/"), 404)

    def test_seed_is_404_without_a_donor(self) -> None:
        request = urllib.request.Request(self.base + "/seed", data=b"{}", method="POST")  # noqa: S310 - local test server
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=2)  # noqa: S310 - local test server
        self.assertEqual(caught.exception.code, 404)


class TestReadyEndpoint(unittest.TestCase):
    def _statuses(self, **options) -> list[int]:
        server = serve(lambda: False, "127.0.0.1", 0, **options)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        found = []
        for path in ("/writer", "/ready"):
            url = f"http://127.0.0.1:{server.server_address[1]}{path}"
            try:
                with urllib.request.urlopen(url, timeout=2) as response:
                    found.append(response.status)
            except urllib.error.HTTPError as error:
                found.append(error.code)
        return found

    def test_a_follower_is_ready_and_no_writer(self) -> None:
        self.assertEqual(self._statuses(is_ready=lambda: True), [503, 200])

    def test_an_instance_that_keeps_nothing_is_not_ready(self) -> None:
        self.assertEqual(self._statuses(is_ready=lambda: False), [503, 503])

    def test_without_a_check_there_is_no_such_path(self) -> None:
        self.assertEqual(self._statuses(), [503, 404])


class TestSeedEndpoint(unittest.TestCase):
    def test_post_seed_answers_the_donor_status(self) -> None:
        bodies: list[bytes] = []

        def seed(body: bytes) -> int:
            bodies.append(body)
            return 202

        server = serve(lambda: False, "127.0.0.1", 0, seed)
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/seed"
            request = urllib.request.Request(url, data=b'{"host": "m3"}', method="POST")
            with urllib.request.urlopen(request, timeout=2) as response:  # noqa: S310 - local test server
                self.assertEqual(response.status, 202)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(bodies, [b'{"host": "m3"}'])

    def _raw_post(self, length: str) -> bytes:
        calls: list[bytes] = []
        server = serve(
            lambda: False, "127.0.0.1", 0, lambda body: calls.append(body) or 202
        )
        try:
            with socket.create_connection(
                ("127.0.0.1", server.server_address[1]), timeout=5
            ) as conn:
                conn.sendall(
                    f"POST /seed HTTP/1.1\r\nHost: x\r\nContent-Length: {length}\r\n\r\n".encode()
                )
                reply = conn.recv(64)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(calls, [])
        return reply

    def test_a_negative_length_is_refused_without_reading_the_body(self) -> None:
        self.assertIn(b" 413 ", self._raw_post("-1"))

    def test_a_malformed_length_is_refused(self) -> None:
        self.assertIn(b" 413 ", self._raw_post("abc"))

    def test_an_idle_client_is_dropped_after_the_timeout(self) -> None:
        server = serve(lambda: False, "127.0.0.1", 0)
        try:
            with socket.create_connection(
                ("127.0.0.1", server.server_address[1]), timeout=REQUEST_TIMEOUT_S + 5
            ) as conn:
                self.assertEqual(conn.recv(1), b"")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
