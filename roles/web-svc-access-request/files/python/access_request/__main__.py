from __future__ import annotations

import logging
import os
import signal
import threading
from wsgiref.simple_server import WSGIRequestHandler, make_server

from .app import from_environment


class Handler(WSGIRequestHandler):
    """
    Attributes:
        timeout: how many seconds a client may stay silent. The service answers
            one client at a time, so a silent one holds up the others and the stop.
    """

    timeout = 5


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    port = int(os.environ["ACCESS_REQUEST_PORT"])
    with make_server(
        "0.0.0.0",  # noqa: S104 - the container network is the only listener scope
        port,
        from_environment(),
        handler_class=Handler,
    ) as server:
        signal.signal(
            signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start()
        )
        server.serve_forever()


if __name__ == "__main__":
    main()
