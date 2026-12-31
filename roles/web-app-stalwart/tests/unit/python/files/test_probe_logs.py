from __future__ import annotations

import importlib.util
import re
import subprocess
import unittest
import unittest.mock as mock

from utils.cache.files import read_text

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
CLIENT = "192.0.2.10"
PLANTED = ["2384f7535be5", "f4efbc6a3f11"]
LINKED = "http://example.org/linked"
REFERER = f"{LINKED}?x={PLANTED[1]}"
REQUEST = {
    "Request_Method": "GET",
    "Request_URI": "/page-c49f",
    "User-Agent": "curl/8.5.0",
    "X-Real-IP": CLIENT,
}
LINE_SPLIT_AT = 16_384

SIGN_IN = (
    "2026-12-24T05:33:03Z INFO Authentication failed (auth.failed) "
    'listenerId = "http", localPort = 8080, remotePort = 37656, '
    'domain = "sign-in-5cef.invalid", reason = "Domain not found", '
    f"remoteIp = {CLIENT}\n"
)
WEBMAIL_SIGN_IN = (
    "errors: <a37e586d> IMAP Error: Login failed for nobody@form-61f6.invalid "
    f"against stalwart from 172.19.0.1 (X-Real-IP: {CLIENT}). AUTHENTICATE PLAIN: "
    "Authentication failed in rcube_imap.php on line 197 "
    "(POST /?_task=login&_action=login)\n"
)
LOGIN_PAGE = (
    "HTTP/1.1 200 OK\r\nSet-Cookie: roundcube_sessid=5a1c; path=/\r\n\r\n"
    '<input type="hidden" name="_token" value="a1b2">'
)
PROBE_ENV = {
    "STALWART_CONTAINER": "stalwart-cid",
    "STALWART_JMAP_URL": "http://localhost:8080/jmap/",
    "STALWART_SMTP_URL": "smtp://localhost:25",
    "STALWART_WEBMAIL_CONTAINER": "webmail-cid",
    "STALWART_WEBMAIL_URL": "http://localhost:80",
}
IMAGE_CONF = (
    r'LogFormat "%h %l %u %t \"%r\" %>s %O \"%{Referer}i\" \"%{User-Agent}i\"" combined'
)


def _load():
    path = ROLE / "tests" / "e2e" / "cli" / "probe" / "logs.py"
    spec = importlib.util.spec_from_file_location("stalwart_logs_probe", str(path))
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


_M = _load()


def _role_conf() -> str:
    return read_text(str(ROLE / "files" / "apache" / "webmail-log.conf"))


def _access_line(conf: str, referer: str, request: dict[str, str] = REQUEST) -> str:
    """Return the line Apache writes under *conf* for a request.

    Args:
        conf: the Apache directives.
        referer: the Referer of the request, "" for none.
        request: what the client sent, by the name SetEnvIf gives it.
    """
    headers = {**request, "Referer": referer}
    variables = {
        name: match[1]
        for header, pattern, name in re.findall(
            r'^SetEnvIf (\S+) "(.*)" (\w+)=\$1$', conf, re.MULTILINE
        )
        if (match := re.search(pattern, headers[header]))
    }
    values = {
        "h": "172.19.0.1",
        "l": "-",
        "u": PLANTED[0],
        "t": "[24/Dec/2026:05:33:03 +0000]",
        "r": f"GET /page-c49f?token={PLANTED[0]} HTTP/1.1",
        "m": "GET",
        "U": "/page-c49f",
        "q": f"?token={PLANTED[0]}",
        "H": "HTTP/1.1",
        ">s": "404",
        "O": "475",
    }
    named = {"i": headers, "e": variables}
    log_format = re.search(r'^LogFormat "(.*)" combined$', conf, re.MULTILINE)[1]
    return re.sub(
        r"%<?\{([^}]+)\}([ie])|%(>?[a-zA-Z])",
        lambda m: named[m[2]].get(m[1]) or "-" if m[1] else values[m[3]],
        log_format.replace('\\"', '"'),
    )


class TestSignInVerdict(unittest.TestCase):
    def _verdict(self, log):
        return _M.event_verdict(
            log, "(auth.failed)", "sign-in-5cef.invalid", CLIENT, PLANTED
        )

    def _webmail_verdict(self, log):
        return _M.event_verdict(
            log, "IMAP Error: Login failed for", "form-61f6.invalid", CLIENT, PLANTED
        )

    def test_the_line_of_a_refused_sign_in_passes(self):
        self.assertEqual(self._verdict(SIGN_IN), "")

    def test_a_silent_container_fails(self):
        self.assertIn("0 lines", self._verdict(""))

    def test_a_line_written_twice_fails(self):
        self.assertIn("2 lines", self._verdict(SIGN_IN * 2))

    def test_a_line_that_names_the_proxy_instead_of_the_client_fails(self):
        self.assertIn(
            "does not name", self._verdict(SIGN_IN.replace(CLIENT, "172.19.0.1"))
        )

    def test_a_planted_word_anywhere_in_the_log_fails(self):
        self.assertIn("holds a query string", self._verdict(SIGN_IN + PLANTED[0]))

    def test_roundcube_passes_with_one_error_line(self):
        self.assertEqual(self._webmail_verdict(WEBMAIL_SIGN_IN), "")
        self.assertIn("0 lines", self._webmail_verdict(""))
        self.assertIn("2 lines", self._webmail_verdict(WEBMAIL_SIGN_IN * 2))


class _Containers:
    """Answer ``container exec ... curl`` and ``container logs`` of the probe.

    Args:
        failing: the action that ends with *failure*, "" for none.
        failure: its exit code and what it prints on stderr.
    """

    def __init__(self, failing: str, failure: tuple[int, str]):
        self.failing = failing
        self.failure = failure
        self.log = ""

    def __call__(self, command, **_):
        if command[1] == self.failing:
            code, words = self.failure
            return subprocess.CompletedProcess(command, code, stdout="", stderr=words)
        if command[1] == "logs":
            return subprocess.CompletedProcess(command, 0, stdout=self.log, stderr="")
        self.log += self._error_line(command)
        return subprocess.CompletedProcess(command, 0, stdout=LOGIN_PAGE, stderr="")

    @staticmethod
    def _error_line(command: list[str]) -> str:
        user = next((word[6:] for word in command if word.startswith("_user=")), "")
        client = next((word[11:] for word in command if word.startswith("X-Real-")), "")
        address = command[-1].removeprefix(PROBE_ENV["STALWART_WEBMAIL_URL"])
        return user and (
            f"errors: <a37e586d> IMAP Error: Login failed for {user} against stalwart "
            f"from 172.19.0.1 (X-Real-IP: {client}). AUTHENTICATE PLAIN: Authentication "
            f"failed (POST {address}&_action=login)\n"
        )


class TestChecks(unittest.TestCase):
    def _reason(self, check, failing, failure):
        with (
            mock.patch.dict(_M.os.environ, PROBE_ENV),
            mock.patch.object(_M.subprocess, "run", _Containers(failing, failure)),
            mock.patch.object(_M.time, "sleep"),
        ):
            return _M.outcome(check)

    def test_a_refused_webmail_sign_in_passes_with_the_line_it_causes(self):
        self.assertEqual(self._reason(_M.check_webmail_sign_in, "", (0, "")), "")

    def test_a_failed_request_is_named_with_its_exit_code_and_words(self):
        for check in (
            _M.check_greeting,
            _M.check_refused_sign_in,
            _M.check_webmail_request,
            _M.check_webmail_sign_in,
        ):
            with self.subTest(check=check.__name__):
                reason = self._reason(check, "exec", (7, "curl: (7) No route\n"))
                self.assertIn(f"{check.__name__}: ", reason)
                self.assertIn("exited 7: curl: (7) No route", reason)

    def test_an_unreadable_log_is_named_with_its_exit_code_and_words(self):
        reason = self._reason(_M.check_greeting, "logs", (1, "No such container\n"))
        self.assertIn("exited 1: No such container", reason)

    def test_a_command_that_hangs_is_named(self):
        hanging = subprocess.TimeoutExpired("container", 90)
        with (
            mock.patch.dict(_M.os.environ, PROBE_ENV),
            mock.patch.object(_M.subprocess, "run", side_effect=hanging),
        ):
            reason = _M.outcome(_M.check_greeting)
        self.assertIn("check_greeting: ", reason)
        self.assertIn("timed out", reason)


class TestWebmailAccessLine(unittest.TestCase):
    def _verdict(self, log, referer):
        return _M.access_verdict(log, "page-c49f", referer, CLIENT, PLANTED)

    def test_the_line_of_the_role_holds_the_referer_without_its_query(self):
        line = _access_line(_role_conf(), REFERER)
        self.assertEqual(self._verdict(line, LINKED), "")
        self.assertIn(f'"GET /page-c49f HTTP/1.1" 404 475 "{LINKED}" "curl', line)

    def test_no_referer_prints_a_dash(self):
        for referer in ("", f"?x={PLANTED[1]}"):
            with self.subTest(referer=referer):
                line = _access_line(_role_conf(), referer)
                self.assertEqual(self._verdict(line, "-"), "")

    def test_no_visitor_makes_the_line_long_enough_to_be_split(self):
        longest = "\xff" * 8190
        line = _access_line(_role_conf(), longest, dict.fromkeys(REQUEST, longest))
        self.assertLess(len(line.replace("\xff", r"\xff")), LINE_SPLIT_AT)

    def test_a_line_without_the_referer_fails(self):
        line = _access_line(_role_conf(), REFERER).replace(LINKED, "-")
        self.assertNotEqual(self._verdict(line, LINKED), "")

    def test_a_format_that_prints_a_query_or_a_user_fails(self):
        role = _role_conf()
        for conf in (
            IMAGE_CONF,
            role.replace("%H", "%H%q"),
            role.replace("%h - -", "%h - %u"),
            role.replace("%<{log_referer}e", "%{Referer}i"),
        ):
            with self.subTest(conf=conf):
                line = _access_line(conf, REFERER)
                self.assertNotEqual(self._verdict(line, LINKED), "")


if __name__ == "__main__":
    unittest.main()
