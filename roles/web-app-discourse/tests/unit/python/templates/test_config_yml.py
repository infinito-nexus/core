"""The rendered launcher config asks nginx for an access line without secrets.

The steps are carried out on strings and the maps are evaluated with Python, so
the real launcher and the real nginx are proven by ``tests/e2e/cli/test.sh`` only.
"""

from __future__ import annotations

import re
import shlex
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-discourse"
TEMPLATE = ROLE / "templates" / "config.yml.j2"
INITIALIZER = "ruby/initializers/log_to_stderr.rb"

SITE = "/etc/nginx/conf.d/discourse.conf"
OUTLETS = "/etc/nginx/conf.d/outlets/before-server/"
INITIALIZERS = "/var/www/discourse/config/initializers/"

LONGEST_GROUP_NAME = 32
LINE_SPLIT_AT = 16_384

UPSTREAM_SITE = """\
log_format log_discourse '[$time_local] "$http_host" $remote_addr "$request" "$http_user_agent" "$sent_http_x_discourse_route" $status $bytes_sent "$http_referer"';

include conf.d/outlets/before-server/*.conf;

server {
  access_log /var/log/nginx/access.log log_discourse;

  include conf.d/outlets/server/*.conf;
}
"""

REQUEST = {
    "remote_addr": "172.20.0.1",
    "remote_user": "PLANTED",
    "time_local": "24/Dec/2026:05:30:36 +0000",
    "request": "GET /about.json?token=PLANTED HTTP/1.1",
    "request_method": "GET",
    "request_uri": "/about.json?token=PLANTED",
    "args": "token=PLANTED",
    "query_string": "token=PLANTED",
    "server_protocol": "HTTP/1.1",
    "status": "200",
    "body_bytes_sent": "1687",
    "http_user_agent": "probe/1",
    "http_x_forwarded_for": "PLANTED, 203.0.113.7",
    "http_x_real_ip": "203.0.113.7",
    "http_referer": "http://example.org/?x=PLANTED",
    "http_cookie": "_t=PLANTED",
    "http_authorization": "Bearer PLANTED",
    "sent_http_x_discourse_route": "about/index",
    "upstream_http_x_discourse_username": "-",
}

TOKEN_ROUTES = (
    "/u/password-reset/",
    "/u/activate-account/",
    "/u/confirm-email-token/",
    "/u/confirm-old-email/",
    "/u/confirm-new-email/",
    "/u/confirm-admin/",
    "/u/confirm-bot-admin/",
    "/session/email-login/",
    "/session/otp/",
    "/email/unsubscribe/",
    "/associate/",
    "/invites/",
    "/invites/show/",
    "/chat/hooks/",
    "/chat-transcript/",
    "/chat-integration/telegram/command/",
    "/discourse-ai/ai-bot/shared-ai-conversations/",
    "/discourse-ai/ai-bot/artifact-shares/",
    "/discourse-ai/ai-bot/artifact-share-key-values/",
    "/workflows/form/",
    "/workflows/form-test/",
    "/workflows/webhook-test/",
    "/workflows/webhooks/",
)


def launcher_steps() -> list[dict]:
    """Return the ``run`` steps of the rendered launcher config."""
    source = read_text(str(TEMPLATE))
    section = source[source.index("\nrun:\n") : source.index("\ndocker_args:")]
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["bool"] = bool

    def lookup(kind: str, relative: str) -> str:
        assert kind == "file", kind
        return read_text(str(ROLE / "files" / relative)).rstrip()

    constants = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)
    rendered = environment.from_string(section).render(
        DISCOURSE_TLS_SELFSIGNED_ENABLED=False,
        DISCOURSE_TOKEN_ROUTES=constants["DISCOURSE_TOKEN_ROUTES"],
        lookup=lookup,
    )
    return load_yaml_str(rendered)["run"]


def carry_out(steps: list[dict], site: str) -> dict[str, str]:
    """Return the files by path once the steps have run.

    Args:
        steps: the ``run`` steps of the launcher config.
        site: the nginx site the image ships.

    Raises:
        LookupError: a ``grep`` step finds no match, which stops the launcher.
    """
    files = {SITE: site}
    for step in steps:
        ((kind, value),) = step.items()
        if kind == "file":
            files[value["path"]] = value["contents"]
        elif kind == "replace":
            name = value["filename"]
            files[name] = files[name].replace(value["from"], value["to"], 1)
        elif value.startswith("grep "):
            *_, text, name = shlex.split(value)
            if text not in files[name]:
                raise LookupError(value)
    return files


def expand(text: str, variables: dict[str, str]) -> str:
    """Replace ``$name`` and ``${name}`` as nginx does.

    Args:
        text: the string of a directive.
        variables: the values by variable name.
    """
    return re.sub(
        r"\$(?:\{(\w+)\}|(\w+))",
        lambda match: variables[match.group(1) or match.group(2)],
        text,
    )


def mapped(rules: str, subject: str) -> str:
    """Return the value an nginx ``map`` gives.

    Args:
        rules: the body of the map block.
        subject: the value of the source variable.
    """
    for pattern, value in re.findall(r'"~([^"]+)"\s+"([^"]*)";', rules):
        flags = re.IGNORECASE if pattern.startswith("*") else 0
        match = re.search(pattern.removeprefix("*"), subject, flags)
        if match:
            return expand(value, match.groupdict())
    default = re.search(r'^\s*default\s+"([^"]*)";', rules, re.MULTILINE)
    return default.group(1) if default else ""


class TestContainerLog(unittest.TestCase):
    def setUp(self) -> None:
        self.files = carry_out(launcher_steps(), UPSTREAM_SITE)
        self.http_level = "".join(
            text for path, text in self.files.items() if path.startswith(OUTLETS)
        )
        self.maps = re.findall(
            r"map \$(\w+) \$(\w+) \{(.*?)\n\s*\}", self.http_level, re.DOTALL
        )

    def _line(self, **request: str) -> str:
        """Return the access log line of one request.

        Args:
            request: the nginx variables that differ from ``REQUEST``.
        """
        logs = re.findall(
            r"^\s*access_log\s+(\S+)\s+(\S+);", self.files[SITE], re.MULTILINE
        )
        self.assertEqual([target for target, _ in logs], ["/dev/stdout"])
        log_format = re.search(
            rf"log_format {logs[0][1]}\s+(?:escape=(\w+)\s+)?([^;]*);",
            self.http_level,
        )
        self.assertIsNotNone(log_format, self.http_level)
        escape, body = log_format.groups()
        variables = {**REQUEST, **request}
        for source, name, rules in self.maps:
            variables[name] = mapped(rules, variables[source])
        if escape in (None, "default"):
            variables = {
                name: value.replace('"', r"\x22") for name, value in variables.items()
            }
        return expand("".join(re.findall(r"'([^']*)'", body)), variables)

    def test_a_request_is_logged_on_stdout_without_anything_private(self) -> None:
        self.assertEqual(
            self._line(),
            "172.20.0.1 - - [24/Dec/2026:05:30:36 +0000] "
            '"GET /about.json HTTP/1.1" 200 1687 "http://example.org/" "probe/1" '
            '"203.0.113.7" "about/index" "-"',
        )

    def test_a_secret_in_the_path_is_redacted(self) -> None:
        for route in TOKEN_ROUTES:
            with self.subTest(route=route):
                line = self._line(request_uri=f"{route}PLANTED/x?y=PLANTED")
                self.assertIn(f'"GET {route}[redacted] HTTP/1.1"', line)
                self.assertNotIn("PLANTED", line)

    def test_a_quote_of_a_visitor_does_not_end_a_field(self) -> None:
        line = self._line(http_user_agent='probe/1" "198.51.100.9')

        self.assertIn(r'"probe/1\x22 \x22198.51.100.9" "203.0.113.7"', line)

    def test_an_ordinary_path_is_logged_as_sent(self) -> None:
        for path in (
            "/",
            "/t/caf%C3%A9/7",
            "/uploads/default/a.png",
            "/u/alice/invited",
            "/workflows/forms/waiting/7/status",
        ):
            with self.subTest(path=path):
                line = self._line(request_uri=path)
                self.assertIn(f'"GET {path} HTTP/1.1"', line)

    def test_the_referrer_is_cut_at_its_query_and_its_fragment(self) -> None:
        page = "https://forum.example/t/caf%C3%A9/7"
        for private in ("?x=PLANTED", "#PLANTED", "?x=PLANTED#PLANTED", "#a?x=PLANTED"):
            with self.subTest(private=private):
                line = self._line(http_referer=f"{page}{private}")
                self.assertIn(f' 1687 "{page}" "probe/1" ', line)
                self.assertNotIn("PLANTED", line)

    def test_a_secret_in_the_path_of_the_referrer_is_redacted(self) -> None:
        for route in TOKEN_ROUTES:
            with self.subTest(route=route):
                page = f"https://forum.example{route}"
                line = self._line(http_referer=f"{page}PLANTED/x?y=PLANTED")
                self.assertIn(f' 1687 "{page}[redacted]" "probe/1" ', line)
                self.assertNotIn("PLANTED", line)

    def test_a_missing_referrer_differs_from_a_sent_one(self) -> None:
        missing = self._line(http_referer="")
        sent = self._line(http_referer="https://forum.example/latest")

        self.assertIn(' 1687 "-" "probe/1" ', missing)
        self.assertIn(' 1687 "https://forum.example/latest" "probe/1" ', sent)

    def test_no_visitor_makes_the_line_long_enough_to_be_split(self) -> None:
        sent = (
            "request_method",
            "request_uri",
            "server_protocol",
            "http_referer",
            "http_user_agent",
            "http_x_real_ip",
        )
        line = self._line(**dict.fromkeys(sent, '"' * 32_000))

        self.assertLess(len(line), LINE_SPLIT_AT)

    def test_an_older_pcre2_takes_every_group_name(self) -> None:
        names = [
            name
            for _, _, rules in self.maps
            for name in re.findall(r"\(\?P<(\w+)>", rules)
        ]

        self.assertLessEqual(max(map(len, names)), LONGEST_GROUP_NAME)

    def test_an_upstream_that_moved_its_access_log_stops_the_build(self) -> None:
        moved = UPSTREAM_SITE.replace("/var/log/nginx/access.log", "/shared/access.log")

        with self.assertRaises(LookupError):
            carry_out(launcher_steps(), moved)

    def test_the_initializer_reaches_the_image_unchanged(self) -> None:
        written = [
            text.rstrip()
            for path, text in self.files.items()
            if path.startswith(INITIALIZERS)
        ]

        self.assertEqual(
            written, [read_text(str(ROLE / "files" / INITIALIZER)).rstrip()]
        )


if __name__ == "__main__":
    unittest.main()
