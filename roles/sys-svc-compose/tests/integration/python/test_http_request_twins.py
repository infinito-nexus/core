# covers: plugins/lookup/http_request_program.py roles/sys-svc-compose/files/javascript/http_request.js roles/sys-svc-compose/files/python/http_request.py
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar, NamedTuple

from plugins.lookup.http_request_program import LookupModule

from . import PROJECT_ROOT

NODE = shutil.which("node")
PROGRAMS = {"python": sys.executable, "javascript": NODE}
READ = ("Accept-Encoding", "Authorization", "Content-Length", "Content-Type", "X-Given")
BODY = json.dumps({"password": "s3cr\"et' ü\n"}, ensure_ascii=False)
STATUSES = (301, 302, 303, 307, 308)


class _Server(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple]] = []

    def _answer(self) -> None:
        length = int(self.headers["Content-Length"] or 0)
        given = {name: self.headers[name] for name in READ}
        self.seen.append((self.command, self.path, given, self.rfile.read(length)))
        path = self.path.partition("?")[0]
        kind, _, rest = path.strip("/").partition("/")
        answer = getattr(self, f"_{kind}")(rest)
        if answer is not None and self.command != "HEAD":
            self.wfile.write(answer)

    def do_GET(self) -> None:
        self._answer()

    def do_HEAD(self) -> None:
        self._answer()

    def do_POST(self) -> None:
        self._answer()

    def do_PUT(self) -> None:
        self._answer()

    def do_DELETE(self) -> None:
        self._answer()

    def _head(self, status: int, **headers: str) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()

    def _plain(self, status: str) -> bytes:
        self._head(int(status))
        return b""

    def _typed(self, status: str) -> bytes:
        self._head(int(status), Content_Type="application/json; charset=utf-8")
        return '{"ü": "\U0001f310"}'.encode()

    def _bytes(self, _rest: str) -> bytes:
        self._head(200, Content_Type="application/octet-stream")
        return b"\xef\xbb\xbfa\xff\xe2\x82b\xf0\x9f\x98"

    def _to(self, rest: str) -> bytes:
        status, _, target = rest.partition("/")
        self._head(int(status), Location=f"/{target}")
        return b"moved"

    def _beside(self, _rest: str) -> bytes:
        self._head(302, Location="typed/200?a=b c")
        return b"moved"

    def _nowhere(self, status: str) -> bytes:
        self._head(int(status))
        return b"moved, but not where to"

    def _elsewhere(self, _rest: str) -> bytes:
        self._head(302, Location="file:///etc/hostname")
        return b"moved"

    def _circle(self, _rest: str) -> bytes:
        self._head(302, Location="/circle")
        return b"moved"

    def _around(self, step: str) -> bytes:
        self._head(302, Location=f"/around/{int(step) + 1}")
        return b"moved"

    def _cut(self, _rest: str) -> bytes:
        self._head(200, Content_Length="100")
        return b"less"

    def _late(self, _rest: str) -> None:
        self.connection.settimeout(10)
        self.connection.recv(1)

    def log_message(self, *_args) -> None:
        pass


class Outcome(NamedTuple):
    failed: bool
    answer: dict | None
    seen: list[tuple]
    said: str


@unittest.skipUnless(NODE, "node is required")
class TestTwins(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Server)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.origin = f"http://127.0.0.1:{cls.server.server_address[1]}"

    def ask(
        self,
        method: str,
        url: str,
        body: str = "",
        headers: dict[str, str] | None = None,
        **variables: str,
    ) -> Outcome:
        """
        Args:
            method: the request method.
            url: the address, or a path on the server of this test.
            body: the request body.
            headers: the extra request headers.
            variables: what else the programs find in their environment.

        Returns:
            What both programs did alike.
        """
        outcomes = {}
        for language, interpreter in PROGRAMS.items():
            program = LookupModule().run(
                [body],
                variables={"playbook_dir": str(PROJECT_ROOT)},
                headers=headers or {},
                language=language,
            )[0]
            _Server.seen.clear()
            done = subprocess.run(
                [interpreter, "-"],
                input=program,
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
                env={
                    "PATH": os.environ["PATH"],
                    "HTTP_PROXY": "http://proxy.invalid:3128",
                    "http_proxy": "http://proxy.invalid:3128",
                    "HTTP_METHOD": method,
                    "HTTP_URL": url if "://" in url else f"{self.origin}{url}",
                    "HTTP_TIMEOUT": "",
                    **variables,
                },
            )
            outcomes[language] = Outcome(
                bool(done.returncode),
                json.loads(done.stdout) if done.stdout else None,
                list(_Server.seen),
                done.stderr,
            )
        python, javascript = outcomes.values()
        self.assertEqual(python[:3], javascript[:3], javascript.said + python.said)
        return javascript

    def test_a_body_and_its_headers_arrive(self) -> None:
        outcome = self.ask("POST", "/typed/201", BODY, {"X-Given": "a header"})
        ((_, _, headers, body),) = outcome.seen
        self.assertEqual(BODY.encode(), body)
        self.assertEqual("a header", headers["X-Given"])
        self.assertEqual("application/json", headers["Content-Type"])
        self.assertEqual(201, outcome.answer["status"])

    def test_a_given_header_replaces_the_content_type(self) -> None:
        outcome = self.ask("POST", "/plain/200", "a=b", {"content-type": "text/plain"})
        self.assertEqual("text/plain", outcome.seen[0][2]["Content-Type"])

    def test_every_method_and_an_error_status_is_an_answer(self) -> None:
        for method in ("GET", "HEAD", "POST", "PUT", "DELETE"):
            for path in ("/plain/200", "/plain/204", "/typed/404", "/typed/503"):
                for body in ("", BODY):
                    with self.subTest(method=method, path=path, body=bool(body)):
                        outcome = self.ask(method, path, body)
                        self.assertEqual(
                            int(path.rpartition("/")[2]), outcome.answer["status"]
                        )

    def test_bytes_that_are_no_text_are_replaced_alike(self) -> None:
        self.assertIn("\ufffd", self.ask("GET", "/bytes").answer["content"])

    def test_a_redirect_is_followed_or_answered_alike(self) -> None:
        given = {"Authorization": "Basic YTpi"}
        for method in ("GET", "HEAD", "POST", "PUT"):
            for status in STATUSES:
                with self.subTest(method=method, status=status):
                    body = BODY if method in ("POST", "PUT") else ""
                    self.ask(method, f"/to/{status}/typed/200", body, given)

    def test_a_redirect_without_a_usable_target_is_the_answer(self) -> None:
        for path in ("/nowhere/302", "/elsewhere"):
            with self.subTest(path=path):
                self.assertEqual(302, self.ask("GET", path).answer["status"])

    def test_a_relative_target_is_found(self) -> None:
        self.assertEqual(200, self.ask("GET", "/beside").answer["status"])

    def test_a_redirect_in_a_circle_ends(self) -> None:
        for path in ("/circle", "/around/1"):
            with self.subTest(path=path):
                self.assertEqual(302, self.ask("GET", path).answer["status"])

    def test_a_connection_that_breaks_is_a_failure(self) -> None:
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            closed = f"http://127.0.0.1:{unused.getsockname()[1]}/"
            for name, url, limit in (
                ("nobody listens", closed, ""),
                ("the answer is cut off", "/cut", ""),
                ("no answer in time", "/late", "1"),
            ):
                with self.subTest(name):
                    outcome = self.ask("GET", url, HTTP_TIMEOUT=limit)
                    self.assertTrue(outcome.failed)
                    self.assertIsNone(outcome.answer)

    def test_a_time_limit_that_is_none_is_refused(self) -> None:
        for limit in ("0", "-1", "1.5", "soon"):
            with self.subTest(limit=limit):
                outcome = self.ask("GET", "/plain/200", HTTP_TIMEOUT=limit)
                self.assertIn(
                    f"HTTP_TIMEOUT must be a positive integer, got '{limit}'",
                    outcome.said,
                )
                self.assertEqual([], outcome.seen)


if __name__ == "__main__":
    unittest.main()
