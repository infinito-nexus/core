# covers: roles/web-svc-logout/** roles/sys-svc-proxy/templates/headers/access_control_allow.conf.j2 roles/sys-svc-proxy/templates/headers/security_headers.lua.j2 plugins/** utils/** group_vars/**
from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from plugins.filter.security_headers import FilterModule
from utils.cache.files import PROJECT_ROOT

TEMPLATE = "roles/web-svc-logout/templates/logout-proxy.conf.j2"
HARNESS = Path(__file__).parent / "fixtures" / "header_filter.lua"
CONDUCTOR = "https://logout.example.test"
ENDPOINT = "/.infinito/legal/consent"
CHOICE = "0a-1f~statistics=0~preferences=1~seen=1"
YEAR = 31536000
NOW = datetime(2028, 3, 1, 22, 30, tzinfo=UTC)
STUBS = {
    "roles/sys-svc-proxy/templates/headers/forwarded_base.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/identity_request_strips.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/upstream_strips.conf.j2": "",
}
PLATFORM_HEADERS = {
    "nosniff": True,
    "referrer_policy": "same-origin",
    "permissions_policy": "camera=()",
    "hsts": {"max_age": YEAR, "include_subdomains": False, "preload": False},
}
LOCATION = re.compile(r"^location = (\S+) \{\n(.*?)^\}", re.MULTILINE | re.DOTALL)
FILTER = re.compile(r"header_filter_by_lua_block \{\n(.*?)\n    \}", re.DOTALL)
HANDED = re.compile(r"set_by_lua_block \$consent_choice \{\n(.*?)\n\}", re.DOTALL)
conductor = importlib.import_module(
    "roles.web-svc-logout.tests.unit.python.templates.test_conductor_assets"
)


def locations(group_names: list[str], scheme: str = "https") -> dict[str, str]:
    """
    Args:
        group_names: the roles deployed on the node.
        scheme: the scheme the site is served with.

    Returns:
        The body of every location the sign-out snippet adds to a site.
    """
    answers = {
        ("proxy_pass", "web-svc-logout"): "proxy_pass http://logout/logout;",
        ("tls", "web-svc-logout"): CONDUCTOR,
        ("tls", "app.example.test"): scheme,
        ("applications",): {},
    }
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        loader=ChoiceLoader([DictLoader(STUBS), FileSystemLoader(str(PROJECT_ROOT))]),
        undefined=StrictUndefined,
        trim_blocks=True,
    )
    env.globals["lookup"] = lambda *terms, **_options: answers[terms[:2]]
    env.filters.update(FilterModule().filters())
    env.filters["to_json"] = json.dumps
    rendered = env.get_template(TEMPLATE).render(
        application_id="web-app-x",
        domain="app.example.test",
        group_names=group_names,
        LEGAL_CONSENT_COOKIE="infinito_consent",
        LEGAL_CONSENT_DOMAIN="example.test",
        LEGAL_CONSENT_ENDPOINT=ENDPOINT,
        LEGAL_CONSENT_MAX_AGE=YEAR,
        LEGAL_CONSENT_HANDOVER_SECONDS=5,
        WEBSERVER_SECURITY_HEADERS=PLATFORM_HEADERS,
    )
    return dict(LOCATION.findall(rendered))


def aged(days: int) -> str:
    """
    Args:
        days: how long ago the visitor answered, negative for a day to come.

    Returns:
        The choice of that day.
    """
    return f"{CHOICE}~day={(NOW - timedelta(days=days)).date()}"


def filtered(body: str, status: int, **variables: str) -> tuple[int, dict[str, str]]:
    """Run the header filter of a location on one answer.

    Args:
        body: the body of the location.
        status: the status of the answer the filter sees.
        variables: the nginx variables of the request.

    Returns:
        The status and the headers the filter sets.
    """
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "filter.lua"
        script.write_text(FILTER.search(body).group(1), encoding="utf-8")
        result = subprocess.run(
            [
                "luajit",
                str(HARNESS),
                str(script),
                str(status),
                f"now={int(NOW.timestamp())}",
                *(f"{name}={value}" for name, value in variables.items()),
            ],
            capture_output=True,
            check=True,
            text=True,
        )
    code, *headers = result.stdout.splitlines()
    return int(code), dict(line.split(": ", 1) for line in headers)


def answered(body: str, status: int, **variables: str) -> tuple[int, str, SimpleCookie]:
    """
    Args:
        body: the body of the location.
        status: the status of the answer the filter sees.
        variables: the nginx variables of the request.

    Returns:
        The status, the redirect target and the cookies the browser gets.
    """
    code, headers = filtered(body, status, **variables)
    sent = {"Location": "", "Set-Cookie": "", **headers}
    return code, sent["Location"], SimpleCookie(sent["Set-Cookie"])


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the rendered header filters")
class TestTheChoiceSurvivesTheSignOut(unittest.TestCase):
    def setUp(self) -> None:
        self.site = locations(["web-svc-logout", "web-svc-legal"])

    def test_the_site_that_cleared_the_cookies_sets_the_choice_again(self) -> None:
        for scheme, secure in (("https", True), ("http", "")):
            with self.subTest(scheme=scheme):
                site = locations(["web-svc-logout", "web-svc-legal"], scheme)
                status, target, cookies = answered(
                    site["/logout"], 200, http_origin=CONDUCTOR, arg_consent=CHOICE
                )
                self.assertEqual((status, len(cookies)), (302, 0))
                path, _, query = target.partition("?")
                self.assertEqual(urlsplit(target).netloc, "")
                name, _, value = query.partition("=")
                _, _, cookies = answered(
                    site[path], 204, http_origin=CONDUCTOR, **{f"arg_{name}": value}
                )
                kept = cookies["infinito_consent"]
                self.assertEqual(kept.value, CHOICE)
                self.assertEqual((kept["domain"], kept["path"]), ("example.test", "/"))
                self.assertEqual(kept["secure"], secure)

    def test_no_page_but_the_conductor_writes_a_choice(self) -> None:
        for origin in ({}, {"http_origin": "https://other.example"}):
            with self.subTest(origin=origin):
                self.assertEqual(
                    answered(self.site["/logout"], 200, arg_consent=CHOICE, **origin),
                    (200, "", SimpleCookie()),
                )
                self.assertEqual(
                    answered(
                        self.site[f"{ENDPOINT}/kept"], 204, arg_choice=CHOICE, **origin
                    ),
                    (204, "", SimpleCookie()),
                )

    def test_a_choice_the_browser_still_holds_stays(self) -> None:
        handed = {"http_origin": CONDUCTOR, "arg_choice": CHOICE}
        for held, cookies in (("0a-1f~statistics=1~seen=1", 0), ("", 1)):
            with self.subTest(held=held):
                self.assertEqual(
                    len(
                        answered(
                            self.site[f"{ENDPOINT}/kept"],
                            204,
                            cookie_infinito_consent=held,
                            **handed,
                        )[2]
                    ),
                    cookies,
                )

    def test_every_answer_keeps_the_security_headers_of_the_site(self) -> None:
        for path, status in (
            ("/logout", 200),
            ("/logout", 502),
            (f"{ENDPOINT}/kept", 204),
        ):
            with self.subTest(path=path, status=status):
                _, headers = filtered(self.site[path], status)
                self.assertEqual(
                    headers,
                    {
                        "X-Content-Type-Options": "nosniff",
                        "Referrer-Policy": "same-origin",
                    },
                )

    def kept(self, choice: str, held: str = "") -> SimpleCookie:
        """
        Args:
            choice: the choice the sign-out page hands over.
            held: the choice the browser still sends.

        Returns:
            The cookies the site sets after it cleared its own.
        """
        return answered(
            self.site[f"{ENDPOINT}/kept"],
            204,
            http_origin=CONDUCTOR,
            arg_choice=choice,
            cookie_infinito_consent=held,
        )[2]

    def test_a_sign_out_does_not_prolong_the_answer(self) -> None:
        for days, left in ((0, YEAR), (1, YEAR), (360, 6 * 86400), (365, 86400)):
            with self.subTest(days=days):
                choice = f"{aged(days)}~count=2"
                cookie = self.kept(choice)["infinito_consent"]
                self.assertEqual(cookie.value, choice)
                self.assertEqual(int(cookie["max-age"]), left)

    def test_an_answer_that_no_longer_counts_is_not_set_again(self) -> None:
        broken = [
            f"{CHOICE}~day={day}" for day in ("", "soon", "2027-13-01", "2027-02-30")
        ]
        for choice in (aged(366), aged(-1), *broken):
            with self.subTest(choice=choice):
                self.assertEqual(self.kept(choice), SimpleCookie())
                self.assertEqual(len(self.kept(aged(1), held=choice)), 1)

    def test_a_value_that_is_no_choice_is_dropped(self) -> None:
        for value in ("", "a;Domain=other.example", "a%0d%0aX", "a b", "a/../b"):
            with self.subTest(value=value):
                self.assertEqual(
                    answered(
                        self.site["/logout"],
                        200,
                        http_origin=CONDUCTOR,
                        arg_consent=value,
                    )[:2],
                    (200, ""),
                )
                self.assertEqual(
                    answered(
                        self.site[f"{ENDPOINT}/kept"],
                        204,
                        http_origin=CONDUCTOR,
                        arg_choice=value,
                    )[2],
                    SimpleCookie(),
                )

    def test_a_slow_sign_out_hands_no_older_choice_back(self) -> None:
        for took, status in (("5", 302), ("6", 200)):
            with self.subTest(took=took):
                self.assertEqual(
                    answered(
                        self.site["/logout"],
                        200,
                        http_origin=CONDUCTOR,
                        arg_consent=CHOICE,
                        took=took,
                    )[0],
                    status,
                )

    def test_a_failed_sign_out_stays_a_failure(self) -> None:
        self.assertEqual(
            answered(
                self.site["/logout"], 502, http_origin=CONDUCTOR, arg_consent=CHOICE
            )[:2],
            (502, ""),
        )


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the check of the day")
class TestTheChoiceOfTheSignOutPage(unittest.TestCase):
    def test_an_answer_that_no_longer_counts_never_reaches_the_page(self) -> None:
        vhost = conductor.render_vhost(group_names=("web-svc-logout", "web-svc-legal"))
        check = HANDED.search(vhost).group(1)
        broken = f"{CHOICE}~day=2027-02-30"
        for choice, counts in (
            (aged(365), True),
            (aged(366), False),
            (aged(-1), False),
            (broken, False),
            (CHOICE, True),
        ):
            with self.subTest(choice=choice):
                program = (
                    f"local ngx = {{time = function() return {int(NOW.timestamp())} end, "
                    f'var = {{consent_choice = "{choice}"}}}}\n'
                    f"io.write((function()\n{check}\nend)())"
                )
                result = subprocess.run(
                    ["luajit", "-e", program],
                    capture_output=True,
                    check=True,
                    text=True,
                )
                self.assertEqual(result.stdout, choice if counts else "")


class TestWithoutTheLegalPages(unittest.TestCase):
    def test_the_sign_out_answers_as_the_image_does(self) -> None:
        site = locations(["web-svc-logout"])
        self.assertEqual(list(site), ["/logout"])
        self.assertIsNone(FILTER.search(site["/logout"]))


if __name__ == "__main__":
    unittest.main()
