"""Serve the access request application.

Environment:
    ACCESS_REQUEST_HOST: address to listen on, see :class:`Server`; empty or
        unset binds every IPv4 address.
    ACCESS_REQUEST_PORT: port to listen on.
"""

from __future__ import annotations

import logging
import os
import socket
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from .app import from_environment


class Server(WSGIServer):
    """A WSGI server bound to one address.

    Args:
        address: the bind address and the TCP port; an address containing ``:``
            binds an IPv6 socket that accepts IPv4 as well, whatever
            ``net.ipv6.bindv6only`` holds.
        handler: the request handler class.
    """

    def __init__(
        self, address: tuple[str, int], handler: type[WSGIRequestHandler]
    ) -> None:
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        super().__init__(address, handler)

    def server_bind(self) -> None:
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    host = os.environ.get("ACCESS_REQUEST_HOST", "")
    port = int(os.environ["ACCESS_REQUEST_PORT"])
    with make_server(host, port, from_environment(), server_class=Server) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
