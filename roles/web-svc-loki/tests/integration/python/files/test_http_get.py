# covers: roles/web-svc-loki/tests/e2e/cli/http_get.sh

from __future__ import annotations

import subprocess
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.cache.files import read_text

if TYPE_CHECKING:
    from collections.abc import Iterator

SCRIPT = PROJECT_ROOT / "roles/web-svc-loki/tests/e2e/cli/http_get.sh"
ANSWER = '{"data":\n\n{"result":[]}}'


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        tenant = self.headers.get("X-Scope-OrgID", "")
        known = self.path == "/loki/api?query=%7Ba%3D%22b%22%7D" and tenant == "one"
        body = ANSWER.encode()
        self.send_response(200 if known else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        pass


@contextmanager
def _server() -> Iterator[int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def _get(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-s", "--", *arguments],
        input=read_text(str(SCRIPT)),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


class TestHttpGet(unittest.TestCase):
    def test_the_answer_comes_back_whole_with_the_header_sent(self) -> None:
        with _server() as port:
            done = _get(
                "--header",
                "X-Scope-OrgID: one",
                f"http://127.0.0.1:{port}/loki/api?query=%7Ba%3D%22b%22%7D",
            )
        self.assertEqual((0, ANSWER), (done.returncode, done.stdout))

    def test_another_status_than_200_fails(self) -> None:
        with _server() as port:
            done = _get(f"http://127.0.0.1:{port}/loki/api")
        self.assertEqual(1, done.returncode)
        self.assertIn("401", done.stderr)

    def test_a_closed_port_fails(self) -> None:
        with _server() as port:
            pass
        self.assertNotEqual(0, _get(f"http://127.0.0.1:{port}/ready").returncode)


if __name__ == "__main__":
    unittest.main()
