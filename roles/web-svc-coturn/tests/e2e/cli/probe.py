#!/usr/bin/env python3
"""Ask a STUN server for a binding over UDP and TCP, the way a client does.

Usage: ``probe.py HOST PORT [--timeout SECONDS]``. Exits 1 and names the
transport when one of them brings no binding response.
"""

from __future__ import annotations

import argparse
import os
import socket
import struct
import sys
import time

HEADER = struct.Struct("!HHI12s")
BINDING_REQUEST = 0x0001
BINDING_RESPONSE = 0x0101
MAGIC_COOKIE = 0x2112A442
ATTEMPT_SECONDS = 2.0


def _is_answer(message: bytes, transaction: bytes) -> bool:
    if len(message) < HEADER.size:
        return False
    kind, _, cookie, echoed = HEADER.unpack_from(message)
    return (kind, cookie, echoed) == (BINDING_RESPONSE, MAGIC_COOKIE, transaction)


def binding(host: str, port: int, kind: socket.SocketKind, wait: float) -> bool:
    """
    Args:
        host: address of the server.
        port: its STUN/TURN port.
        kind: ``SOCK_DGRAM`` or ``SOCK_STREAM``.
        wait: seconds one attempt may take.

    Returns:
        Whether the server answered this request.
    """
    transaction = os.urandom(12)
    request = HEADER.pack(BINDING_REQUEST, 0, MAGIC_COOKIE, transaction)
    try:
        with socket.socket(socket.AF_INET, kind) as client:
            client.settimeout(wait)
            client.connect((host, port))
            client.sendall(request)
            return _is_answer(client.recv(2048), transaction)
    except OSError:
        return False


def answers(host: str, port: int, kind: socket.SocketKind, timeout: float) -> bool:
    """
    Args:
        host: address of the server.
        port: its STUN/TURN port.
        kind: ``SOCK_DGRAM`` or ``SOCK_STREAM``.
        timeout: seconds to keep asking, since one datagram can get lost.
    """
    deadline = time.monotonic() + timeout
    while True:
        wait = min(ATTEMPT_SECONDS, max(deadline - time.monotonic(), 0.1))
        if binding(host, port, kind, wait):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(0.5, max(deadline - time.monotonic(), 0)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("port", type=int)
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)

    closed = []
    for name, kind in (("udp", socket.SOCK_DGRAM), ("tcp", socket.SOCK_STREAM)):
        served = answers(args.host, args.port, kind, args.timeout)
        print(f"STUN binding over {name}: {'answered' if served else 'no answer'}")
        if not served:
            closed.append(name)
    if closed:
        print(
            f"coturn does not answer on {args.host}:{args.port} over {', '.join(closed)}",
            file=sys.stderr,
        )
    return 1 if closed else 0


if __name__ == "__main__":
    sys.exit(main())
