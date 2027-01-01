"""Sources on loopback: good ones, slow ones, and ones that deliver no usable file."""

from __future__ import annotations

import http.server
import os
import threading
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256, sha512
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

CHUNK = b"0" * 4096
CHUNKS = 400
SERVED = CHUNK * CHUNKS
SUMS = {
    "sha256": sha256(SERVED).hexdigest(),
    "sha512": sha512(SERVED).hexdigest(),
}


class _Mirror(http.server.BaseHTTPRequestHandler):
    """Answers by the first folder of the address.

    ``/fast/`` answers at once, ``/late/`` after half a second and ``/slow/``
    trickles. ``/silent/`` never answers. ``/torn/`` breaks off half way and
    ``/second/`` does so the first time only. ``/wrong/`` is fast and delivers
    other content.
    """

    def do_GET(self) -> None:
        kind = self.path.split("/")[1]
        self.server.asked[kind] += 1
        if kind == "silent":
            self.server.closing.wait()
            return
        if kind not in {"fast", "late", "slow", "torn", "second", "wrong"}:
            self.send_error(404)
            return
        if kind == "late" and self.server.closing.wait(0.5):
            return
        torn = kind == "torn" or (kind == "second" and self.server.asked[kind] == 1)
        self.send_response(200)
        self.send_header("Content-Length", str(len(SERVED)))
        self.end_headers()
        for _ in range(CHUNKS // 2 if torn else CHUNKS):
            self.wfile.write(b"1" * len(CHUNK) if kind == "wrong" else CHUNK)
            if kind == "slow" and self.server.closing.wait(0.5):
                return

    def log_message(self, *_args: object) -> None:
        return


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Mirror)
        self.closing = threading.Event()
        self.asked: Counter[str] = Counter()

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
