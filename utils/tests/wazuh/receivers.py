"""Stand-ins for the Telegram API and for a mail server, which keep what they are sent."""

from __future__ import annotations

import email
import email.policy
import http.server
import json
import socketserver
import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from collections.abc import Iterator

TELEGRAM, MAIL = "telegram", "mail"
SENT = {"ok": True, "result": {"message_id": 1, "date": 0, "chat": {"id": 1}}}


class _Telegram(http.server.BaseHTTPRequestHandler):
    kept: ClassVar[list[dict[str, Any]]]

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        sent = json.loads(self.rfile.read(length))
        self.kept.append({"kind": TELEGRAM, "at": time.time(), "text": sent["text"]})
        answer = json.dumps(SENT).encode()
        self.send_response(http.HTTPStatus.OK)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *_words: object) -> None:
        return


class _Mail(socketserver.StreamRequestHandler):
    kept: ClassVar[list[dict[str, Any]]]

    def say(self, line: str) -> None:
        self.wfile.write(f"{line}\r\n".encode())

    def body(self) -> bytes:
        lines = []
        for line in self.rfile:
            text = line.rstrip(b"\r\n")
            if text == b".":
                break
            lines.append(text.removeprefix(b"."))
        return b"\n".join(lines)

    def handle(self) -> None:
        self.say("220 stand-in")
        for line in self.rfile:
            word = line.decode().strip().upper().partition(" ")[0]
            if word == "QUIT":
                self.say("221 bye")
                return
            if word == "DATA":
                self.say("354 go on")
                read = email.message_from_bytes(
                    self.body(), policy=email.policy.default
                )
                self.kept.append(
                    {
                        "kind": MAIL,
                        "at": time.time(),
                        "to": str(read["To"]),
                        "subject": str(read["Subject"]),
                        "text": read.get_body(("plain", "html")).get_content(),
                    }
                )
            self.say("250 ok")


@contextmanager
def receivers(host: str, telegram: int, mail: int) -> Iterator[list[dict[str, Any]]]:
    """
    Args:
        host: the address both listen on.
        telegram: port of the stand-in for the Telegram API, 0 for a free one.
        mail: port of the stand-in for the mail server, 0 for a free one.

    Yields:
        What arrived, oldest first: ``kind``, the time ``at`` and the ``text`` of
        each message, ``to`` and ``subject`` of a mail.
    """
    kept: list[dict[str, Any]] = []
    servers = (
        http.server.ThreadingHTTPServer(
            (host, telegram), type("Telegram", (_Telegram,), {"kept": kept})
        ),
        socketserver.ThreadingTCPServer(
            (host, mail), type("Mail", (_Mail,), {"kept": kept})
        ),
    )
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield kept
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
