"""Package mirrors on loopback: one is fast, one trickles, one never answers."""

from __future__ import annotations

import http.server
import os
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

CHUNK = b"0" * 4096
CHUNKS = 400


class _Mirror(http.server.BaseHTTPRequestHandler):
    """Answers below ``/fast/``, trickles below ``/slow/``, hangs below ``/silent/``."""

    def do_GET(self) -> None:
        kind = self.path.split("/")[1]
        if kind == "silent":
            self.server.closing.wait()
            return
        if kind not in {"fast", "slow"}:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(CHUNKS * len(CHUNK)))
        self.end_headers()
        for _ in range(CHUNKS):
            self.wfile.write(CHUNK)
            if kind == "slow" and self.server.closing.wait(0.5):
                return

    def log_message(self, *_args: object) -> None:
        return


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Mirror)
        self.closing = threading.Event()

    def handle_error(self, *_args: object) -> None:
        return


@contextmanager
def serving() -> Iterator[str]:
    """
    Returns:
        The address below which the mirrors answer.
    """
    with _Server() as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.closing.set()
            server.shutdown()
            thread.join()


def direct_env(**extra: str) -> dict[str, str]:
    """
    Args:
        extra: variables on top of the environment.

    Returns:
        The environment without a proxy, which would hide loopback.
    """
    kept = {
        name: value
        for name, value in os.environ.items()
        if not name.lower().endswith("_proxy")
    }
    return {**kept, **extra}
