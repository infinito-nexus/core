"""The HTTP listener the control-plane servers share."""

from __future__ import annotations

import socket
from http.server import ThreadingHTTPServer
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from http.server import BaseHTTPRequestHandler


def bearer(headers: Mapping[str, str]) -> str:
    """Return the token of a ``Bearer`` authorization header, or ``""``.

    Args:
        headers: the request headers.
    """
    value = headers.get("Authorization") or ""
    return value[7:] if value.startswith("Bearer ") else ""


class Server(ThreadingHTTPServer):
    """A threading HTTP server bound to one address.

    Args:
        host: the bind address; one containing ``:`` binds an IPv6 socket that
            accepts IPv4 as well, whatever ``net.ipv6.bindv6only`` holds, and
            an empty one binds every IPv4 address.
        port: the TCP port.
        handler: the request handler class.
    """

    def __init__(
        self, host: str, port: int, handler: type[BaseHTTPRequestHandler]
    ) -> None:
        self.address_family = socket.AF_INET6 if ":" in host else socket.AF_INET
        super().__init__((host, port), handler)

    def server_bind(self) -> None:
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()
