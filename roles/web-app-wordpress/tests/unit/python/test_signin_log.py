from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO, StringIO, TextIOWrapper
from threading import Thread
from unittest import TestCase, main, mock

from utils.cache.files import PROJECT_ROOT

PROBE = PROJECT_ROOT / "roles/web-app-wordpress/tests/e2e/cli/signin_log.py"
ACCOUNT = "administrator"
HOST = "blog.example.org"
RUN = "727d22f0-767f-48fb-8901-5e26cc5f69c3"
VISITOR = "2001:db8::727d:22f0:767f"
SEEN = f"{VISITOR} - - [25/Dec/2026:12:29:39 +0000]"
SIGNIN = f'{{"event":"signin_failed","user":"{ACCOUNT}","srcip":"{VISITOR}"}}'
BROWSER = f'{SEEN} "GET /{RUN} HTTP/1.1" 301 313 "-" "probe\\" 200 \\"' + (
    r"\xff" * 188 + '"'
)
ACCESS = [
    BROWSER,
    f'{SEEN} "GET /{RUN}%0A192.0.2.66%20-%20-%20forged HTTP/1.1" 301 340 "-" "probe"',
    f'{SEEN} "GET /.ht-{RUN} HTTP/1.1" 403 445 "-" "probe"',
    f'{SEEN} "FOO /wp-includes/css/dashicons.min.css HTTP/1.1" 501 503 "-" "probe"',
]
ERROR = (
    "[Fri Dec 25 12:29:39.922351 2026] [authz_core:error] [pid 13830] "
    f"[client {VISITOR}] AH01630: client denied by server configuration: "
    f"/var/www/html/.ht-{RUN}"
)
PROOFS = [*ACCESS, ERROR, SIGNIN]
OTHERS = [
    "[Fri Dec 25 12:29:39.403031 2026] [mpm_prefork:notice] [pid 13823] AH00163: resuming",
    f'{SEEN} "POST /wp-login.php HTTP/1.1" 200 10917 "-" "probe"',
]


def load_probe():
    """Returns:
    The module ``tests/e2e/cli/signin_log.py``.
    """
    spec = spec_from_file_location("wordpress_signin_log", str(PROBE))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestVerdict(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.probe = load_probe()

    def judge(self, lines):
        return self.probe.verdict([f"{line}\n" for line in lines], ACCOUNT, RUN)

    def test_the_lines_of_the_change_pass(self) -> None:
        good, report = self.judge([*OTHERS, *PROOFS])

        self.assertTrue(good, report)
        self.assertEqual(len(report), len(PROOFS))

    def test_each_line_is_needed(self) -> None:
        for proof in PROOFS:
            with self.subTest(proof=proof[:80]):
                good, report = self.judge([line for line in PROOFS if line != proof])

                self.assertFalse(good)
                self.assertEqual(
                    1, sum(line.startswith("MISSING") for line in report), report
                )

    def test_a_line_of_another_visitor_proves_nothing(self) -> None:
        good, _ = self.judge([line.replace(VISITOR, "192.0.2.7") for line in PROOFS])

        self.assertFalse(good)

    def test_a_line_docker_would_cut_proves_nothing(self) -> None:
        long = BROWSER.replace(r"\xff", r"\xff" * 30)

        good, _ = self.judge([long, *PROOFS[1:]])

        self.assertFalse(good)

    def test_a_field_the_browser_name_ended_proves_nothing(self) -> None:
        good, _ = self.judge([BROWSER.replace('\\"', '"'), *PROOFS[1:]])

        self.assertFalse(good)

    def test_a_secret_anywhere_fails_and_is_not_repeated(self) -> None:
        for place, secret in self.probe.secrets(RUN).items():
            with self.subTest(place=place):
                good, report = self.judge([*PROOFS, f"AH00135: /?api_key={secret}"])

                self.assertFalse(good)
                self.assertIn(f"LEAKED: the {place} secret", report)
                self.assertNotIn(secret, "\n".join(report))


class Recorder(BaseHTTPRequestHandler):
    def handle_one_request(self) -> None:
        self.raw_requestline = self.rfile.readline()
        self.parse_request()
        sent = int(self.headers["Content-Length"]) if self.command == "POST" else 0
        body = self.rfile.read(sent).decode()
        self.server.seen.append((self.requestline, self.headers, body))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        return


class TestSend(TestCase):
    def setUp(self) -> None:
        self.server = HTTPServer(("127.0.0.1", 0), Recorder)
        self.server.seen = []
        thread = Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def test_every_request_reaches_the_server_as_the_visitor_means_it(self) -> None:
        probe = load_probe()
        url = f"http://127.0.0.1:{self.server.server_port}"
        with redirect_stdout(StringIO()):
            self.assertEqual(0, probe.main(["send", url, HOST, ACCOUNT, RUN]))

        lines, headers, bodies = zip(*self.server.seen, strict=True)
        query = f"?api_key=query-{RUN} HTTP/1.1"
        self.assertEqual(
            [
                f"GET /{RUN}{query}",
                f"GET /{RUN}%0A192.0.2.66%20-%20-%20forged{query}",
                f"GET {f'/{RUN}'.ljust(4097, 'a')}{query}",
                f"GET /.ht-{RUN}{query}",
                f"FOO /wp-includes/css/dashicons.min.css{query}",
                f"POST /wp-login.php{query}",
            ],
            list(lines),
        )
        self.assertEqual('probe" 200 "' + "\xff" * 8000, headers[0]["User-Agent"])
        self.assertEqual(
            f"log={ACCOUNT}&pwd=password-{RUN}&wp-submit=Log+In", bodies[-1]
        )
        for sent in headers:
            self.assertEqual(HOST, sent["Host"])
            self.assertEqual(VISITOR, sent["X-Real-IP"])
            self.assertIn(f"referer-{RUN}", sent["Referer"])


class TestCheck(TestCase):
    def run_check(self, log: bytes) -> tuple[int, str]:
        probe = load_probe()
        with (
            mock.patch("sys.stdin", TextIOWrapper(BytesIO(log), encoding="utf-8")),
            redirect_stdout(StringIO()) as printed,
        ):
            return probe.main(["check", ACCOUNT, RUN]), printed.getvalue()

    def test_the_exit_code_follows_the_verdict(self) -> None:
        self.assertEqual(0, self.run_check("\n".join(PROOFS).encode())[0])
        self.assertEqual(1, self.run_check(b"")[0])

    def test_a_byte_that_is_no_text_does_not_end_the_check(self) -> None:
        code, printed = self.run_check(b"\xff\n" + "\n".join(PROOFS).encode())

        self.assertEqual(0, code, printed)

    def test_a_wrong_call_names_the_right_one(self) -> None:
        with redirect_stderr(StringIO()) as printed:
            self.assertEqual(2, load_probe().main(["check"]))

        self.assertIn("check ACCOUNT RUN", printed.getvalue())


if __name__ == "__main__":
    main()
