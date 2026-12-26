from __future__ import annotations

import re
import shlex
import unittest
from dataclasses import dataclass, field

from utils.cache.files import PROJECT_ROOT, read_text

CONFIG = (
    PROJECT_ROOT / "roles" / "web-app-wordpress" / "files" / "apache" / "logging.conf"
)
DOCKER_LINE_BYTES = 16384
VISITOR = "203.0.113.7"
CLAIMED = "192.0.2.66"
PROXY = "172.30.0.2"
DIRECTIVE = re.compile(r"%[<>-]?(?:\{(?P<name>[^}]+)\})?(?P<kind>[a-zA-Z])")
CONDITION = re.compile(r"%\{(\w+)\} (=~|!~) /(.+?)/(?= \|\| |>$)")
QUOTED = r'"((?:[^"\\]|\\.)*)"'
ACCESS_LINE = re.compile(rf'(\S+) - - \[[^]]+\] {QUOTED} (\d+) \d+ "-" {QUOTED}')
ERROR_LINE = re.compile(r"\[.+?\] \[\S+:error\] \[pid \d+\] : \[client ([^]]+)\] (.+)")


@dataclass
class Request:
    """
    Args:
        path: the decoded path.
        query: the query string without its question mark.
        user: the name of a basic auth header.
        headers: the request headers, one character per raw byte.
        status: the status of the answer.
    """

    path: str
    query: str = ""
    user: str = "-"
    headers: dict[str, str] = field(default_factory=dict)
    status: str = "200"


def escaped(value: str) -> str:
    return "".join(
        char
        if " " <= char <= "~" and char not in '"\\'
        else f"\\{char}"
        if char in '"\\'
        else f"\\x{ord(char):02x}"
        for char in value
    )


def directives() -> list[list[str]]:
    lines = read_text(str(CONFIG)).splitlines()
    return [shlex.split(line) for line in lines if line.strip()]


def environment(request: Request) -> dict[str, str]:
    found = {}
    for name, *arguments in directives():
        if name != "SetEnvIf":
            continue
        attribute, pattern, assignment = arguments
        value = (
            request.path
            if attribute == "Request_URI"
            else request.headers.get(attribute, "")
        )
        match = re.search(pattern, value, re.DOTALL)
        if match:
            variable, template = assignment.split("=", 1)
            found[variable] = template.replace("$1", match[1])
    return found


def rendered(directive: str, request: Request) -> str:
    """
    Args:
        directive: ``LogFormat`` or ``ErrorLogFormat``.
        request: the request it prints.

    Returns:
        The line httpd writes for the request.
    """
    layout = next(line[1] for line in directives() if line[0] == directive)
    env = environment(request)
    headers = {**request.headers, "X-Real-IP": VISITOR}
    target = request.path + (f"?{request.query}" if request.query else "")
    plain = {
        "a": CLAIMED,
        "h": PROXY,
        "m": "POST",
        "s": request.status,
        "H": "HTTP/1.1",
        "O": "512",
        "t": "[24/Dec/2026:13:00:00 +0000]",
        "l": "error",
        "P": "19",
        "E": "",
        "M": "AH01630: client denied by server configuration",
        "r": f"POST {target} HTTP/1.1",
        "U": request.path,
        "q": f"?{request.query}",
        "u": request.user,
    }

    def value(match: re.Match[str]) -> str:
        if match["kind"] == "e":
            return escaped(env.get(match["name"], "-"))
        if match["kind"] == "i":
            return escaped(headers.get(match["name"], "-"))
        return escaped(plain[match["kind"]])

    return DIRECTIVE.sub(value, layout)


def core_levels(method: str, path: str = "/") -> list[str]:
    """
    Args:
        method: the method of a request.
        path: the path of a request.

    Returns:
        The log levels the file sets for that request.
    """
    levels, applies = [], True
    values = {"REQUEST_METHOD": method, "REQUEST_URI": path}
    for name, *arguments in directives():
        if name == "<If":
            applies = any(
                bool(re.search(pattern, values[name])) == (operator == "=~")
                for name, operator, pattern in CONDITION.findall(arguments[0])
            )
        elif name == "</If>":
            applies = True
        elif name == "LogLevel" and applies:
            levels += arguments
    return levels


def access(request: Request) -> tuple[str, ...]:
    """
    Args:
        request: the request httpd logs.

    Returns:
        What a log reader takes out of its access line: address, request, status and browser.
    """
    found = ACCESS_LINE.fullmatch(rendered("LogFormat", request))
    return found.groups() if found else ()


class TestTheAccessLine(unittest.TestCase):
    def test_a_refused_sign_in_shows_visitor_path_and_status(self) -> None:
        self.assertEqual(
            access(Request("/wp-json/wp/v2/users", status="401")),
            (VISITOR, "POST /wp-json/wp/v2/users HTTP/1.1", "401", "-"),
        )

    def test_the_browser_a_visitor_names_cannot_end_its_field(self) -> None:
        *_, browser = access(Request("/", headers={"User-Agent": 'curl" 200 "x'}))
        self.assertEqual(browser, 'curl\\" 200 \\"x')

    def test_no_query_string_no_referer_and_no_typed_name_reach_the_line(self) -> None:
        self.assertEqual(
            access(
                Request(
                    "/wp-login.php",
                    query="action=rp&key=RESET-KEY",
                    user="evil 200",
                    headers={"Referer": "https://blog.example/?token=REFERER-TOKEN"},
                )
            ),
            (VISITOR, "POST /wp-login.php HTTP/1.1", "200", "-"),
        )

    def test_raw_bytes_never_reach_the_length_at_which_docker_cuts(self) -> None:
        raw = "\xff" * 9000
        request = Request("/" + raw, headers={"User-Agent": raw, "Referer": raw})
        self.assertLess(len(rendered("LogFormat", request)), DOCKER_LINE_BYTES)
        self.assertEqual(access(request)[0], VISITOR)

    def test_a_line_break_in_the_path_stays_inside_the_line(self) -> None:
        address, request, *_ = access(Request("/a\n192.0.2.66 - - forged"))
        self.assertEqual(address, VISITOR)
        self.assertEqual(request, "POST /a\\x0a192.0.2.66 - - forged HTTP/1.1")


class TestTheErrorLine(unittest.TestCase):
    def test_it_names_the_visitor_and_leaves_the_referer_out(self) -> None:
        line = rendered(
            "ErrorLogFormat",
            Request("/", headers={"Referer": "https://blog.example/?token=T0KEN"}),
        )
        found = ERROR_LINE.fullmatch(line.replace("\\ ", " "))
        self.assertEqual(
            found and found.groups(),
            (VISITOR, "AH01630: client denied by server configuration"),
        )

    def test_the_error_that_quotes_the_whole_request_is_left_out(self) -> None:
        for method, path in (("FOO", "/"), ("GET", "/" + "a" * 9000)):
            with self.subTest(method=method):
                self.assertEqual(core_levels(method, path), ["core:crit"])

    def test_every_method_wordpress_answers_keeps_its_errors(self) -> None:
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            with self.subTest(method=method):
                self.assertEqual(core_levels(method), [])


if __name__ == "__main__":
    unittest.main()
