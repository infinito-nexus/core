#!/usr/bin/env python3
"""Run a command on this host that calls a port inside a pod.

Args:
    1: the pods, as ``container exec`` takes them.
    2: the port inside the pod.
    3...: the command of the image that joins its stdin and stdout to that port,
        ``--``, and the command to run here; it reads the stdin of this program.

Environment:
    Each variable that names ``127.0.0.1:<port>`` names the relay for the command.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

BAD_GATEWAY = 502
HOST = "127.0.0.1"
CONNECTIONS = Path("/proc/net/tcp")
ESTABLISHED = "01"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


def _written(address: tuple[str, int]) -> str:
    host, port = address
    number = int.from_bytes(socket.inet_aton(host), sys.byteorder)
    return f"{number:08X}:{port:04X}"


def owner_of(caller: tuple[str, int], server: tuple[str, int]) -> int | None:
    """
    Args:
        caller: the address and the port a call comes from, on this host.
        server: the address and the port it goes to.

    Returns:
        The number of the account that holds the open call, None once its
        program let go of it: the kernel names root then, whoever it was.
    """
    wanted = [_written(caller), _written(server), ESTABLISHED]
    for line in CONNECTIONS.read_text().splitlines():
        fields = line.split()
        if fields[1:4] == wanted:
            return int(fields[7])
    return None


class Relay(BaseHTTPRequestHandler):
    """Hand each request to a command and its output back as the answer.

    Args:
        connect: the argv that reads a request on stdin and writes the answer.
    """

    protocol_version = "HTTP/1.1"

    def __init__(self, *args, connect: Sequence[str], **kwargs) -> None:
        self.connect = connect
        super().__init__(*args, **kwargs)

    def relay(self) -> None:
        self.close_connection = True
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        fields = "".join(
            f"{key}: {value}\r\n"
            for key, value in self.headers.items()
            if key.lower() != "connection"
        )
        head = f"{self.requestline}\r\n{fields}Connection: close\r\n\r\n"
        done = subprocess.run(
            self.connect,
            input=head.encode("latin-1") + body,
            stdout=subprocess.PIPE,
            check=False,
        )
        if done.stdout:
            self.wfile.write(done.stdout)
        else:
            self.send_error(BAD_GATEWAY)

    def log_message(self, *_args: object) -> None:
        pass


for method in METHODS:
    setattr(Relay, f"do_{method}", Relay.relay)


class Server(ThreadingHTTPServer):
    """
    Args:
        address: the address and the port to listen on.
        handler: what answers a call.
        account: the number of the only account that gets an answer.
    """

    def __init__(self, address: tuple[str, int], handler: Any, account: int) -> None:
        self.account = account
        super().__init__(address, handler)

    def verify_request(self, _request: Any, client_address: tuple[str, int]) -> bool:
        return owner_of(client_address, self.server_address) == self.account


def run(
    connect: Sequence[str], port: str, command: Sequence[str], env: Mapping[str, str]
) -> int:
    """
    Args:
        connect: the argv that hands one request to the port in the pod.
        port: the port inside the pod.
        command: the argv to run on this host.
        env: its environment.

    Returns:
        The exit status of the command.
    """
    server = Server((HOST, 0), partial(Relay, connect=connect), os.getuid())
    with server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        there = re.compile(rf"{re.escape(HOST)}:{port}(?!\d)")
        here = f"{HOST}:{server.server_port}"
        given = {key: there.sub(here, value) for key, value in env.items()}
        try:
            return subprocess.run(command, env=given, check=False).returncode
        finally:
            server.shutdown()


def main(argv: Sequence[str]) -> int:
    split = argv.index("--")
    pods, port, *joined = argv[:split]
    connect = ["container", "exec", "-i", pods, *joined]
    return run(connect, port, argv[split + 1 :], os.environ)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
