from __future__ import annotations

import argparse
import json
import logging
import socket
import ssl
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from provider.linkedin import Client, LinkedIn, Request
from provider.store import Store

LOG = logging.getLogger("provider")
HEALTH_TIMEOUT_SECONDS = 5


def load(path: str) -> dict:
    return json.loads(Path(path).read_text())


def application(config: dict) -> LinkedIn:
    clients = {
        client_id: Client(
            secret=str(client["secret"]),
            name=str(client["name"]),
            redirect_uris=tuple(str(uri) for uri in client["redirect_uris"]),
        )
        for client_id, client in config["linkedin"]["clients"].items()
    }
    return LinkedIn(Store(), clients)


def handler_for(app: LinkedIn) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _dispatch(self, method: str) -> None:
            url = urllib.parse.urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            request = Request(
                method=method,
                path=url.path,
                query=dict(urllib.parse.parse_qsl(url.query, keep_blank_values=True)),
                headers={key.lower(): value for key, value in self.headers.items()},
                body=self.rfile.read(length) if length else b"",
            )
            response = app.handle(request)
            self.send_response(response.status)
            for name, value in response.headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(response.body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(response.body)

        def do_GET(self) -> None:
            self._dispatch(self.command)

        def do_HEAD(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch(self.command)

        def do_PUT(self) -> None:
            self._dispatch(self.command)

        def do_DELETE(self) -> None:
            self._dispatch(self.command)

        def log_message(self, message: str, *args: object) -> None:
            LOG.info("%s %s", self.address_string(), message % args)

    return Handler


class Server(ThreadingHTTPServer):
    """A threading HTTP server bound to one address.

    Args:
        address: the bind address and port; an address containing ``:`` binds
            an IPv6 socket that accepts IPv4 as well, whatever
            ``net.ipv6.bindv6only`` holds, and an empty one binds every IPv4
            address.
        handler: the request handler class.
    """

    def __init__(
        self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler]
    ) -> None:
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        super().__init__(address, handler)

    def server_bind(self) -> None:
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def serve(config: dict) -> int:
    handler = handler_for(application(config))
    host = config.get("host", "")
    plain = Server((host, int(config["http_port"])), handler)
    secure = Server((host, int(config["https_port"])), handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(config["certificate"], config["key"])
    secure.socket = context.wrap_socket(secure.socket, server_side=True)
    threading.Thread(target=secure.serve_forever, daemon=True).start()
    LOG.info("serving LinkedIn on %s and %s", config["http_port"], config["https_port"])
    plain.serve_forever()
    return 0


def health(config: dict) -> int:
    url = f"http://127.0.0.1:{int(config['http_port'])}/__fake/health"
    try:
        with urllib.request.urlopen(url, timeout=HEALTH_TIMEOUT_SECONDS) as answer:
            return 0 if answer.status == 200 else 1
    except (urllib.error.URLError, OSError):
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="provider")
    parser.add_argument("command", choices=("serve", "health"))
    parser.add_argument("--config", required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    config = load(args.config)
    return serve(config) if args.command == "serve" else health(config)


if __name__ == "__main__":
    sys.exit(main())
