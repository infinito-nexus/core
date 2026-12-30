# covers: roles/sys-svc-proxy/templates/paths/** roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/tests/unit/*/**
from __future__ import annotations

import re
import unittest

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from . import PROJECT_ROOT

SERVER_HOOK = "roles/sys-front-inj-all/templates/server.conf.j2"
NAMELESS_SEGMENT = "roles/sys-svc-proxy/templates/paths/nameless_segment.conf.j2"
STUBBED_INCLUDES = {
    "roles/sys-svc-app-control/templates/nginx/paused.conf.j2": "",
    "roles/sys-front-crawlers/templates/nginx/server.conf.j2": "",
    "roles/web-svc-logout/templates/logout-proxy.conf.j2": "",
    "roles/web-svc-logout/templates/backchannel-seal.conf.j2": "",
}
RULE = re.compile(
    r'^if \(\$request_uri ~\* "([^"]+)"\) \{\s*return 400;\s*\}$', re.MULTILINE
)

DOT_DOT = (
    "/..",
    "/../login",
    "/open/../closed/",
    "/open/..",
    "/open/..?x=1",
    "/open/..#x",
    "/open/%2e%2e/closed/",
    "/open/%2E./closed/",
    "/open/.%2e%2fclosed/",
    "/open%2F..%2Fclosed/",
    "/open/..;/closed/",
    "/open/..%3Bx=1/closed/",
    "/open;../closed/",
    "/open%3b..;x/closed/",
    "/a..b.js/../closed/",
    "/open/..\\closed/",
    "/open\\closed/",
)
HARMLESS = (
    "/",
    "/open/",
    "/.well-known/webfinger",
    "/open?next=/../;x=1&other=..",
    "/open?path=C:\\x",
    "/open?;../x",
    "/open;x=1/page",
    "/owner/repository/compare/main..feature",
    "/owner/repository/compare/main...feature",
    "/files/..hidden/a..",
    "/files/...",
    "/files/%5Cserver",
    "/cool/https%3A%2F%2Fcloud.example%2Findex.php/ws",
)
NAMELESS = (
    "/;/closed",
    "/;x=1/closed",
    "/%3bx/closed",
    "/%3Bx/closed",
    "/.;/closed",
    "/%2e;x=1/closed",
    "/open/;x/closed",
    "/open%2f;x/closed",
)


def refuses(template: str, logout: bool = False) -> re.Pattern:
    """
    Args:
        template: the nginx template that carries the refusal.
        logout: whether the vhost injects the logout proxy.

    Returns:
        The pattern of raw request URIs the rendered template answers with 400.
    """
    environment = Environment(
        loader=ChoiceLoader(
            [DictLoader(STUBBED_INCLUDES), FileSystemLoader(str(PROJECT_ROOT))]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    rendered = environment.get_template(template).render(
        application_id="web-app-x",
        group_names=[],
        inj_enabled={"legal": False, "logout": logout},
    )
    (pattern,) = RULE.findall(rendered)
    return re.compile(pattern, re.IGNORECASE)


class TestRefusedPaths(unittest.TestCase):
    def test_every_vhost_refuses_a_path_that_climbs(self) -> None:
        for logout in (True, False):
            pattern = refuses(SERVER_HOOK, logout)
            for uri in DOT_DOT:
                with self.subTest(logout=logout, uri=uri):
                    self.assertRegex(uri, pattern)

    def test_a_java_vhost_refuses_a_segment_without_a_name(self) -> None:
        pattern = refuses(NAMELESS_SEGMENT)
        for uri in NAMELESS:
            with self.subTest(uri=uri):
                self.assertRegex(uri, pattern)

    def test_other_paths_and_any_query_string_pass_both(self) -> None:
        for template in (SERVER_HOOK, NAMELESS_SEGMENT):
            pattern = refuses(template)
            for uri in HARMLESS:
                with self.subTest(template=template, uri=uri):
                    self.assertNotRegex(uri, pattern)

    def test_only_a_java_vhost_refuses_a_file_named_after_a_semicolon(self) -> None:
        self.assertNotRegex("/files/;note.txt", refuses(SERVER_HOOK))
        self.assertRegex("/files/;note.txt", refuses(NAMELESS_SEGMENT))


if __name__ == "__main__":
    unittest.main()
