"""A mail server that keeps what Keycloak sends, for the invitations of a lab."""

from __future__ import annotations

import re
import socketserver
import threading
from email import message_from_bytes, policy

LINK = re.compile(r"https?://\S+[?&](?:key|token)=\S+")


class Session(socketserver.StreamRequestHandler):
    def say(self, line: str) -> None:
        self.wfile.write(f"{line}\r\n".encode())

    def handle(self) -> None:
        self.say("220 lab")
        for raw in self.rfile:
            command = raw.decode().strip().upper()
            if command == "DATA":
                self.say("354 go on")
                self.server.keep(self.message())
            elif command == "QUIT":
                self.say("221 bye")
                return
            self.say("250 fine")

    def message(self) -> bytes:
        """
        Returns:
            The lines of a message up to the lone dot that ends it.
        """
        lines = []
        for raw in self.rfile:
            if raw == b".\r\n":
                break
            lines.append(raw.removeprefix(b"."))
        return b"".join(lines)


class Mailbox(socketserver.ThreadingTCPServer):
    """
    Args:
        address: the address of this machine the containers reach.
    """

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: str) -> None:
        super().__init__((address, 0), Session)
        self.links: dict[str, str] = {}
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def keep(self, raw: bytes) -> None:
        """
        Args:
            raw: a message, whose action link is kept under its recipient.
        """
        message = message_from_bytes(raw, policy=policy.default)
        text = message.get_body(("plain",)).get_content()
        self.links[str(message["To"])] = LINK.search(text).group(0)

    def settings(self) -> dict[str, str]:
        """
        Returns:
            The ``smtpServer`` of a realm that sends its mail here.
        """
        host, port = self.server_address
        return {"host": host, "port": str(port), "from": "realm@example.com"}

    def close(self) -> None:
        self.shutdown()
        self.server_close()
