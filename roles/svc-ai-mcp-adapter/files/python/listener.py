"""The adapter's HTTP listener, serving both families on an IPv6 address."""

from __future__ import annotations

import os
import socket
from http.server import ThreadingHTTPServer


class Server(ThreadingHTTPServer):
    """A threading HTTP server bound to one address.

    Args:
        host: the bind address; one containing ``:`` binds an IPv6 socket that
            accepts IPv4 as well, whatever ``net.ipv6.bindv6only`` holds, and
            an empty one binds every IPv4 address.
        port: the TCP port.
        handler: the request handler class.
    """

    def __init__(self, host, port, handler):
        self.address_family = socket.AF_INET6 if ":" in host else socket.AF_INET
        super().__init__((host, port), handler)

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def serve(handler):
    """Serve ``handler`` forever on the address the environment names.

    Args:
        handler: the request handler class.

    Environment:
        ADAPTER_HOST: address to listen on, see :class:`Server`; unset on an
            IPv4-only network.
        ADAPTER_PORT: port to listen on.
    """
    host, port = os.environ.get("ADAPTER_HOST", ""), int(os.environ["ADAPTER_PORT"])
    Server(host, port, handler).serve_forever()
