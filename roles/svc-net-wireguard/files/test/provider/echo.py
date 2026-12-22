"""Usage:
  python3 echo.py <port>...

Args:
  port: a TCP port to listen on.
"""

from __future__ import annotations

import ipaddress
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def seen(client: str) -> str:
    """Args:
        client: the address the socket reports for the peer.

    Returns:
        The peer's source address, an IPv4-mapped one unmapped.
    """
    address = ipaddress.ip_address(client.split("%", 1)[0])
    mapped = getattr(address, "ipv4_mapped", None)
    return str(mapped or address)


class Echo(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = (seen(self.client_address[0]) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        return


class DualStack(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def server(port: int) -> ThreadingHTTPServer:
    """Args:
        port: the TCP port to listen on.

    Returns:
        A dual-stack server on *port*, or an IPv4 one where IPv6 is unavailable.
    """
    try:
        return DualStack(("::", port), Echo)
    except OSError:
        return ThreadingHTTPServer(("0.0.0.0", port), Echo)  # noqa: S104 - lab echo answers on every test interface


def main(ports: list[str]) -> int:
    listeners = [server(int(port)) for port in ports]
    threads = [threading.Thread(target=one.serve_forever) for one in listeners]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
