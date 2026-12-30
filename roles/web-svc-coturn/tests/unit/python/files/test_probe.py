# covers: roles/web-svc-coturn/tests/e2e/cli/probe.py
"""The deploy check tells a coturn that answers from a port that stays closed."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import socket
import threading
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

SCRIPT_PATH = Path(PROJECT_ROOT) / "roles/web-svc-coturn/tests/e2e/cli/probe.py"
HOST = "127.0.0.1"


def _load():
    spec = importlib.util.spec_from_file_location("coturn_probe", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROBE = _load()


def _binding_response(request: bytes) -> bytes:
    _, _, cookie, transaction = PROBE.HEADER.unpack(request)
    return PROBE.HEADER.pack(PROBE.BINDING_RESPONSE, 0, cookie, transaction)


def _foreign_response(request: bytes) -> bytes:
    return _binding_response(request)[:-12] + bytes(12)


def _echo(request: bytes) -> bytes:
    return request


def _serve_udp(server: socket.socket, reply: Callable[[bytes], bytes]) -> None:
    with contextlib.suppress(OSError):
        while (received := server.recvfrom(2048))[0]:
            request, client = received
            server.sendto(reply(request), client)


def _serve_tcp(server: socket.socket, reply: Callable[[bytes], bytes]) -> None:
    with contextlib.suppress(OSError):
        while True:
            connection, _ = server.accept()
            with connection:
                connection.sendall(reply(connection.recv(2048)))


@contextlib.contextmanager
def server(
    udp: Callable[[bytes], bytes] | None, tcp: Callable[[bytes], bytes] | None
) -> Iterator[int]:
    """
    Args:
        udp: turns a request into the UDP answer; None leaves UDP unanswered.
        tcp: the same for TCP; None leaves the port closed.

    Yields:
        The port both transports share.
    """
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as datagram,
    ):
        stream.bind((HOST, 0))
        port = stream.getsockname()[1]
        datagram.bind((HOST, port))
        if udp:
            threading.Thread(
                target=_serve_udp, args=(datagram, udp), daemon=True
            ).start()
        if tcp:
            stream.listen()
            threading.Thread(target=_serve_tcp, args=(stream, tcp), daemon=True).start()
        try:
            yield port
        finally:
            for bound in (stream, datagram):
                with contextlib.suppress(OSError):
                    bound.shutdown(socket.SHUT_RDWR)


def _probe(port: int) -> tuple[int, str]:
    """Returns:
    The exit code and what the probe wrote to stderr.
    """
    errors = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
        code = PROBE.main([HOST, str(port), "--timeout", "0.2"])
    return code, errors.getvalue()


class TestTheProbeSeesAClosedTurnPort(unittest.TestCase):
    def test_a_server_on_both_transports_passes(self) -> None:
        with server(_binding_response, _binding_response) as port:
            self.assertEqual(_probe(port), (0, ""))

    def test_each_missing_transport_fails_and_is_named(self) -> None:
        for udp, tcp, named in (
            (None, _binding_response, "over udp"),
            (_binding_response, None, "over tcp"),
            (None, None, "over udp, tcp"),
        ):
            with self.subTest(named=named), server(udp, tcp) as port:
                code, errors = _probe(port)
                self.assertEqual(code, 1)
                self.assertIn(named, errors)

    def test_an_answer_to_nobody_or_an_echo_is_no_binding(self) -> None:
        for reply in (_foreign_response, _echo):
            with self.subTest(reply=reply.__name__), server(reply, reply) as port:
                self.assertEqual(_probe(port)[0], 1)


if __name__ == "__main__":
    unittest.main()
