from __future__ import annotations

import contextlib
import http.client
import socket
import ssl
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

DOMAIN = "app.example"
ANSWER_SECONDS = 5
PAUSE_SECONDS = 0.05


class Visitor(threading.Thread):
    """Asks one server again and again, each time over a new connection.

    Args:
        address: the address of the server.
        port: the port it serves HTTPS on.
        known: the certificates the visitor accepts, as one PEM text.

    Attributes:
        answered: how many requests got a page.
        certificate: the certificate of the last page, as PEM text.
        seen: every certificate a page came with.
        failures: when and why each other request failed.
    """

    def __init__(self, address: str, port: int, known: str) -> None:
        super().__init__(daemon=True)
        self.address = address
        self.port = port
        self.trust = ssl.create_default_context(cadata=known)
        self.done = threading.Event()
        self.answered = 0
        self.certificate = ""
        self.seen: set[str] = set()
        self.failures: list[str] = []

    def ask(self) -> str:
        """
        Returns:
            The certificate the page came with.

        Raises:
            OSError: no connection, or a certificate the visitor does not accept.
            http.client.HTTPException: an answer that is not the page.
        """
        with (
            socket.create_connection(
                (self.address, self.port), ANSWER_SECONDS
            ) as connection,
            self.trust.wrap_socket(connection, server_hostname=DOMAIN) as secure,
        ):
            secure.sendall(
                f"GET / HTTP/1.1\r\nHost: {DOMAIN}\r\nConnection: close\r\n\r\n".encode()
            )
            answer = http.client.HTTPResponse(secure)
            answer.begin()
            answer.read()
            if answer.status != http.client.OK:
                raise http.client.HTTPException(f"status {answer.status}")
            return ssl.DER_cert_to_PEM_cert(secure.getpeercert(binary_form=True))

    def run(self) -> None:
        while not self.done.is_set():
            try:
                self.certificate = self.ask()
            except (OSError, http.client.HTTPException) as exc:
                self.failures.append(f"{time.strftime('%H:%M:%S')} {exc!r}")
            else:
                self.answered += 1
                self.seen.add(self.certificate)
            self.done.wait(PAUSE_SECONDS)


@contextlib.contextmanager
def visitors(
    addresses: Mapping[str, str], port: int, known: str
) -> Iterator[dict[str, Visitor]]:
    """
    Args:
        addresses: the address of each server.
        port: the port they serve HTTPS on.
        known: the certificates the visitors accept, as one PEM text.

    Yields:
        One visitor per server, who asks until the block ends.
    """
    asked = {
        server: Visitor(address, port, known) for server, address in addresses.items()
    }
    for visitor in asked.values():
        visitor.start()
    try:
        yield asked
    finally:
        for visitor in asked.values():
            visitor.done.set()
        for visitor in asked.values():
            visitor.join()


def until(what: str, check: Callable[[], bool], seconds: int) -> None:
    """
    Args:
        what: what is waited for, in words.
        check: tells whether it is there.
        seconds: how long to wait.

    Raises:
        AssertionError: it is not there in time.
    """
    end = time.monotonic() + seconds
    while not check():
        if time.monotonic() >= end:
            raise AssertionError(f"not within {seconds} seconds: {what}")
        time.sleep(0.2)
