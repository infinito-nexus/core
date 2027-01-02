# covers: utils/tests/wazuh/sign_in.py
from __future__ import annotations

import base64
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from utils.tests.wazuh import sign_in
from utils.tests.wazuh.sign_in import (
    NO_ANSWER,
    NO_FORM,
    UNCLEAR,
    Browser,
    give_wrong_password,
)

ACCOUNT, PASSWORD = "probe-1", "nobody's & password"
FORM = """<form method="post" action="{action}">
<input type="hidden" name="_token" value="{token}">
<input type="{kind}" name="user[name]">
<input type="checkbox" name="remember" value="1">
<input type="password" name="user[password]"></form>"""


class Application(BaseHTTPRequestHandler):
    """An application whose first page the server names by ``start``."""

    def do_GET(self) -> None:
        start = self.server.start
        if start == "basic":
            given = self.headers.get("Authorization", "")
            if given:
                self.server.given.append(base64.b64decode(given.split()[1]).decode())
            self.answer(401, "", "WWW-Authenticate", 'Basic realm="here"')
        elif self.path == "/login":
            self.answer(200, self.form(), "Set-Cookie", "session=one")
        elif self.path == "/inside":
            self.answer(200, "Welcome")
        elif start == "form":
            self.answer(302, "", "Location", "/login")
        elif start == "link":
            self.answer(
                200,
                '<form action="/find"><input name="q"></form><a href="/login">Enter</a>',
            )
        elif start == "words":
            self.answer(200, '<a href="/about">About</a><a href="/login">Sign in</a>')
        else:
            self.answer(200, '<script src="app.js"></script>')

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        given = {name: values[0] for name, values in parse_qs(body).items()}
        self.server.given.append(given)
        known = self.headers.get("Cookie") == "session=one"
        if self.path != "/session" or not known or given.get("_token") != "t1":
            self.answer(500, "broken")
        elif self.server.lets_in:
            self.answer(302, "", "Location", "/inside")
        else:
            self.answer(200, self.form())

    def form(self) -> str:
        return FORM.format(action="/session", token="t1", kind=self.server.kind)

    def answer(self, status: int, text: str, *header: str) -> None:
        self.send_response(status)
        if header:
            self.send_header(*header)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def log_message(self, *_: object) -> None:
        return


class TestAWrongPassword(unittest.TestCase):
    def setUp(self) -> None:
        self.server = ThreadingHTTPServer((sign_in.HERE, 0), Application)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.server.given = []
        self.server.kind, self.server.lets_in = "text", False
        self.port = self.server.server_address[1]
        ports = unittest.mock.patch.object(sign_in, "PORTS", (self.port,))
        ports.start()
        self.addCleanup(ports.stop)

    def sign_in(self, start: str, port: int | None = None) -> str:
        self.server.start = start
        with tempfile.TemporaryDirectory() as folder:
            return give_wrong_password(
                Browser(Path(folder)),
                f"http://app.example:{port or self.port}/",
                ACCOUNT,
                PASSWORD,
            )

    def test_it_reaches_the_form_wherever_the_application_has_it(self) -> None:
        for start in ("form", "link", "words"):
            with self.subTest(start=start):
                self.server.given.clear()
                self.assertEqual("", self.sign_in(start))
                (given,) = self.server.given
                self.assertEqual(
                    {
                        "_token": "t1",
                        "user[name]": ACCOUNT,
                        "user[password]": PASSWORD,
                    },
                    given,
                )

    def test_a_form_that_asks_for_an_address_gets_one(self) -> None:
        self.server.kind = "email"
        self.assertEqual("", self.sign_in("form"))
        self.assertEqual(f"{ACCOUNT}@example.org", self.server.given[0]["user[name]"])

    def test_a_question_of_the_browser_is_answered(self) -> None:
        self.assertEqual("", self.sign_in("basic"))
        self.assertEqual([f"{ACCOUNT}:{PASSWORD}"], self.server.given)

    def test_nothing_is_said_to_be_refused_without_a_refusal(self) -> None:
        self.assertEqual(NO_FORM, self.sign_in("script"))
        self.assertEqual([], self.server.given)
        self.server.lets_in = True
        self.assertEqual(UNCLEAR, self.sign_in("form"))

    def test_an_application_that_is_down_is_named(self) -> None:
        self.assertEqual(NO_ANSWER, self.sign_in("form", port=1))


if __name__ == "__main__":
    unittest.main()
