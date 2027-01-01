"""Relay a ``mariadb-backup`` xbstream between two instances over the network of the engine.

Either side ends the copy when no byte has moved for the seconds in
``MARIADB_SEED_SILENCE``: the network tells nobody that a server is gone, and a backup
can wait for a lock for ever. The instance without a copy then asks again. Without the
variable both sides wait as long as it takes.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import select
import socket
import sys
import time
from pathlib import Path
from typing import BinaryIO

CHUNK = 1 << 20
NONCE_BYTES = 32
DIGEST_BYTES = hashlib.sha256().digest_size
HANDSHAKE_TIMEOUT = 2.0
SILENCE = "MARIADB_SEED_SILENCE"
SENDER_LABEL = b"sender:"
RECEIVER_LABEL = b"receiver:"


class ReceiverRejectedError(ConnectionError):
    pass


class ImpatientPipe:
    """A pipe whose reads raise ``TimeoutError`` when nothing arrives.

    Args:
        pipe: the readable end.
        silence: seconds without a byte; ``None`` waits forever.
    """

    def __init__(self, pipe: BinaryIO, silence: float | None) -> None:
        self._pipe = pipe
        self._silence = silence

    def read(self, size: int) -> bytes:
        ready, _, _ = select.select([self._pipe], [], [], self._silence)
        if not ready:
            raise TimeoutError(f"no byte to send for {self._silence} seconds")
        return os.read(self._pipe.fileno(), size)


def given_silence() -> float | None:
    """
    Returns:
        The seconds without a byte that end a copy, or ``None`` when nobody set them.
    """
    given = os.environ.get(SILENCE)
    return float(given) if given else None


def read_secret(path: str) -> bytes:
    """Read the shared secret.

    Args:
        path: file holding the secret; surrounding whitespace is ignored.

    Returns:
        the secret bytes.
    """
    secret = Path(path).read_bytes().strip()
    if not secret:
        raise ValueError(f"seed_relay: secret file {path} is empty")
    return secret


def answer(secret: bytes, label: bytes, address: str, nonce: bytes) -> bytes:
    """Compute the handshake answer.

    Args:
        secret: shared secret.
        label: ``SENDER_LABEL`` or ``RECEIVER_LABEL``.
        address: the challenger's address as the answering side sees it.
        nonce: the challenge, ``NONCE_BYTES`` long.

    Returns:
        HMAC-SHA256 of *label* + *address* + *nonce* under *secret*.
    """
    message = label + address.encode() + nonce
    return hmac.new(secret, message, hashlib.sha256).digest()


def read_exact(conn: socket.socket, size: int) -> bytes:
    """Read exactly *size* bytes, or fewer when the peer closes early.

    Args:
        conn: connected socket.
        size: number of bytes wanted.
    """
    data = b""
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            break
        data += chunk
    return data


def pump(source: BinaryIO | ImpatientPipe, sink: BinaryIO) -> int:
    """Copy *source* into *sink* until EOF.

    Args:
        source: readable binary stream.
        sink: writable binary stream.

    Returns:
        the number of bytes copied.
    """
    total = 0
    while chunk := source.read(CHUNK):
        sink.write(chunk)
        total += len(chunk)
    sink.flush()
    return total


def authenticated(conn: socket.socket, secret: bytes) -> bool:
    """Challenge a freshly accepted peer.

    Args:
        conn: accepted connection.
        secret: shared secret.

    Returns:
        True when the peer proved it holds *secret*.
    """
    nonce = secrets.token_bytes(NONCE_BYTES)
    try:
        conn.settimeout(HANDSHAKE_TIMEOUT)
        own = conn.getsockname()[0]
        conn.sendall(nonce)
        reply = read_exact(conn, DIGEST_BYTES)
    except OSError:
        return False
    return hmac.compare_digest(reply, answer(secret, SENDER_LABEL, own, nonce))


def proved_receiver(conn: socket.socket, secret: bytes) -> bool:
    """Answer the sender's challenge, so the backup only reaches a peer holding *secret*.

    Args:
        conn: accepted connection whose sender already authenticated.
        secret: shared secret.
    """
    try:
        conn.settimeout(HANDSHAKE_TIMEOUT)
        sender = conn.getpeername()[0]
        nonce = read_exact(conn, NONCE_BYTES)
        if len(nonce) != NONCE_BYTES:
            return False
        conn.sendall(answer(secret, RECEIVER_LABEL, sender, nonce))
    except OSError:
        return False
    return True


def receive(
    port: int,
    sink: BinaryIO,
    secret: bytes,
    host: str = "0.0.0.0",  # noqa: S104 - the receiver must accept the donor over the engine overlay
    accept_timeout: float | None = None,
    silence: float | None = None,
) -> int:
    """Accept connections on *port* until one authenticates, then copy it into *sink*.

    Args:
        port: TCP port to listen on.
        sink: writable binary stream.
        secret: shared secret the sender must prove.
        host: bind address.
        accept_timeout: seconds to wait for a sender before raising
            ``TimeoutError``; ``None`` waits forever.
        silence: seconds without a byte of the copy before raising
            ``TimeoutError``; ``None`` waits forever.
    """
    with socket.create_server((host, port), reuse_port=False) as server:
        server.settimeout(accept_timeout)
        while True:
            conn, peer = server.accept()
            with conn:
                if not authenticated(conn, secret) or not proved_receiver(conn, secret):
                    sys.stderr.write(
                        f"seed_relay: rejected unauthenticated peer {peer[0]}\n"
                    )
                    continue
                conn.settimeout(silence)
                with conn.makefile("rb") as stream:
                    return pump(stream, sink)


def send(
    host: str,
    port: int,
    source: BinaryIO | ImpatientPipe,
    secret: bytes,
    attempts: int = 60,
    delay: float = 2.0,
    silence: float | None = None,
) -> int:
    """Connect to *host*:*port*, retrying while the receiver starts, and send *source*.

    Args:
        host: receiver address.
        port: receiver port.
        source: readable binary stream.
        secret: shared secret answering the receiver's challenge.
        attempts: connection attempts before giving up.
        delay: seconds between attempts.
        silence: seconds without a byte taken before raising ``TimeoutError``;
            ``None`` waits forever.
    """
    last: OSError | None = None
    for _ in range(attempts):
        try:
            conn = socket.create_connection((host, port), timeout=HANDSHAKE_TIMEOUT)
            receiver, own = conn.getpeername()[0], conn.getsockname()[0]
            nonce = read_exact(conn, NONCE_BYTES)
            if len(nonce) != NONCE_BYTES:
                conn.close()
                raise ConnectionError(
                    "seed_relay: receiver closed before its challenge"
                )
            conn.sendall(answer(secret, SENDER_LABEL, receiver, nonce))
        except OSError as error:
            last = error
            time.sleep(delay)
            continue
        challenge = secrets.token_bytes(NONCE_BYTES)
        try:
            conn.sendall(challenge)
            reply = read_exact(conn, DIGEST_BYTES)
        except OSError:
            reply = b""
        if not hmac.compare_digest(
            reply, answer(secret, RECEIVER_LABEL, own, challenge)
        ):
            conn.close()
            raise ReceiverRejectedError(
                f"seed_relay: {host}:{port} did not prove the shared secret"
            )
        conn.settimeout(silence)
        with conn, conn.makefile("wb") as stream:
            return pump(source, stream)
    raise ConnectionError(f"seed_relay: {host}:{port} unreachable: {last}")


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[0] == "recv":
        receive(
            int(argv[1]),
            sys.stdout.buffer,
            read_secret(argv[2]),
            accept_timeout=float(argv[3]),
            silence=given_silence(),
        )
        return 0
    if len(argv) == 4 and argv[0] == "send":
        send(
            argv[1],
            int(argv[2]),
            ImpatientPipe(sys.stdin.buffer, given_silence()),
            read_secret(argv[3]),
            silence=given_silence(),
        )
        return 0
    sys.stderr.write(__doc__ or "")
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
