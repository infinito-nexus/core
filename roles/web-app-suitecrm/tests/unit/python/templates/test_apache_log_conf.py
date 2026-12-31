from __future__ import annotations

import re
import shlex
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-suitecrm"
FIELD_MAX_BYTES = 64
TOKEN_REQUEST_MAX_BYTES = 1000


def _directives() -> list[list[str]]:
    env = Environment(
        loader=FileSystemLoader(str(ROLE / "templates")),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        autoescape=select_autoescape(),
    )
    rendered = env.get_template("apache-log.conf.j2").render(
        SUITECRM_SIGNIN_LOG_FIELD_MAX_BYTES=FIELD_MAX_BYTES,
        SUITECRM_SIGNIN_LOG_TOKEN_REQUEST_MAX_BYTES=TOKEN_REQUEST_MAX_BYTES,
    )
    return [shlex.split(line) for line in rendered.splitlines()]


def _arguments(name: str) -> list[list[str]]:
    return [words[1:] for words in _directives() if words[0] == name]


def _access_line(method: str, path: str, query: str, headers: dict[str, str]) -> str:
    """
    Args:
        method: method of the request.
        path: path of the request line, without the query string.
        query: query string of the request line.
        headers: request headers.

    Returns:
        The line of the `combined` format, which the virtual host of the base image uses.
    """
    attributes = {"Request_Method": method, "Request_URI": path, **headers}
    environment = {}
    for attribute, pattern, assignment in _arguments("SetEnvIf"):
        match = re.search(pattern, attributes.get(attribute, ""), re.DOTALL)
        name, _, value = assignment.partition("=")
        if match:
            environment[name] = value.replace("$1", match.group(1))

    def expand(field: re.Match) -> str:
        argument, letter = field.group(1), field.group(2)
        if letter == "e":
            return environment.get(argument, "-")
        if letter == "i":
            return headers.get(argument, "-")
        return {
            "r": f"{method} {path}?{query} HTTP/1.1",
            "q": f"?{query}",
            "U": path,
            "m": method,
            "u": "visitor-made-user",
        }.get(letter, letter)

    formats = {nickname: text for text, nickname in _arguments("LogFormat")}
    return re.sub(r"%[<>]?(?:\{([^}]*)\})?([a-zA-Z])", expand, formats["combined"])


def _body_limit(target: str) -> int:
    """
    Args:
        target: path and query string as the visitor sent them.

    Returns:
        The most bytes Apache reads of the body of that request, 0 for no limit.
    """
    limit = 0
    applies = True
    for words in _directives():
        if words[0] == "<If":
            pattern = re.fullmatch(r"%\{THE_REQUEST\} =~ m\|(.+)\|>", words[1]).group(1)
            applies = bool(re.search(pattern, f"POST {target} HTTP/1.1"))
        elif words[0] == "</If>":
            applies = True
        elif words[0] == "LimitRequestBody" and applies:
            limit = int(words[1])
    return limit


class TestApacheLogConf(unittest.TestCase):
    def test_a_token_request_stays_small_enough_to_be_read_twice(self) -> None:
        for target in (
            "/legacy/Api/access_token",
            "/legacy/Api/access_token?x=/y",
            "/legacy/Api/index.php/access_token",
        ):
            with self.subTest(target=target):
                self.assertEqual(TOKEN_REQUEST_MAX_BYTES, _body_limit(target))

    def test_an_upload_keeps_its_size(self) -> None:
        for target in ("/legacy/index.php", "/legacy/Api/V8/module"):
            with self.subTest(target=target):
                self.assertEqual(0, _body_limit(target))

    def test_the_access_line_names_the_request_without_its_secrets(self) -> None:
        line = _access_line(
            "GET",
            "/legacy/ical_server.php",
            "key=in-the-query",
            {"User-Agent": "calendar", "Referer": "https://x.test/?key=in-the-referer"},
        )

        self.assertIn('"GET /legacy/ical_server.php H"', line)
        self.assertIn('"calendar"', line)
        self.assertNotIn("in-the-query", line)
        self.assertNotIn("in-the-referer", line)
        self.assertNotIn("visitor-made-user", line)

    def test_a_calendar_link_is_logged_without_the_key_in_its_path(self) -> None:
        for equals in ("=", "%3D", "%3d"):
            path = f"/vcal_server.php/type{equals}vfb&key{equals}in-the-path&email"
            with self.subTest(equals=equals):
                line = _access_line("GET", path, "", {"User-Agent": "calendar"})

                self.assertIn('"GET /vcal_server.php/type H"', line)

    def test_every_field_of_the_visitor_is_cut(self) -> None:
        line = _access_line(
            "M" * 8000, "/" + "p" * 8000, "", {"User-Agent": "a\n" * 4000}
        )

        self.assertEqual(line.count("M"), FIELD_MAX_BYTES)
        self.assertEqual(line.count("p"), FIELD_MAX_BYTES - 1)
        self.assertEqual(line.count("a\n"), FIELD_MAX_BYTES // 2)


if __name__ == "__main__":
    unittest.main()
