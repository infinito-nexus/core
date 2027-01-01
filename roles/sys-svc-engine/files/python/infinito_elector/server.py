"""The health checks and the requests of the other instances.

``GET /writer``: HAProxy routes writes by it. ``GET /ready``: Kubernetes moves on
to the next instance by it. ``POST /seed``: a peer's re-seed request.
"""

from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

MAX_SEED_BODY = 4096
REQUEST_TIMEOUT_S = 5


def make_handler(
    is_writer: Callable[[], bool],
    seed: Callable[[bytes], int] | None = None,
    is_ready: Callable[[], bool] | None = None,
) -> type[BaseHTTPRequestHandler]:
    """A request handler answering 200 on ``/writer`` while *is_writer*
    holds and on ``/ready`` while *is_ready* does, 503 otherwise, *seed*'s
    status on ``POST /seed`` (called with the body), and 404 on any other path."""

    checks = {"/writer": is_writer}
    if is_ready is not None:
        checks["/ready"] = is_ready

    class Handler(BaseHTTPRequestHandler):
        timeout = REQUEST_TIMEOUT_S

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path not in checks:
                self._reply(404, b"not found\n")
            elif checks[path]():
                self._reply(200, path[1:].encode() + b"\n")
            else:
                self._reply(503, b"read-only\n")

        def do_POST(self) -> None:
            if seed is None or self.path.split("?", 1)[0] != "/seed":
                self._reply(404, b"not found\n")
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_SEED_BODY:
                self._reply(413, b"too large\n")
                return
            self._reply(seed(self.rfile.read(length)), b"seed\n")

        def _reply(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            return

    return Handler


class QuietServer(ThreadingHTTPServer):
    """Drop a client that hung up early, as HAProxy's health check does, without a traceback."""

    def handle_error(self, request: object, client_address: object) -> None:
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def serve(
    is_writer: Callable[[], bool],
    host: str,
    port: int,
    seed: Callable[[bytes], int] | None = None,
    is_ready: Callable[[], bool] | None = None,
) -> ThreadingHTTPServer:
    """Start the status server on a daemon thread and return it."""
    server = QuietServer((host, port), make_handler(is_writer, seed, is_ready))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
