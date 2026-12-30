# covers: roles/web-app-jellyfin/templates/nginx/** roles/web-app-jellyfin/meta/server.yml roles/web-app-jellyfin/tests/unit/*/** utils/** roles/sys-svc-proxy/templates/**
"""Who may update an account through the public vhost of Jellyfin."""

from __future__ import annotations

import posixpath
import re
import unittest
from urllib.parse import unquote

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVER

ROLE = "web-app-jellyfin"
ROLE_DIR = PROJECT_ROOT / "roles" / ROLE
STUBBED_INCLUDES = dict.fromkeys(
    (
        "roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2",
        "roles/sys-svc-proxy/templates/headers/access_control_allow.conf.j2",
        "roles/sys-svc-proxy/templates/headers/forwarded.conf.j2",
    ),
    "",
)
ACCOUNT = "0f8fad5b-d9cb-469f-a165-70867728950e"
ACCOUNT_UPDATES = (
    "/Users",
    "/Users/",
    f"/Users?userId={ACCOUNT}",
    f"/Users/{ACCOUNT}",
    f"/Users/{ACCOUNT}/",
    f"/users/{ACCOUNT.replace('-', '').upper()}",
    f"/emby/Users/{ACCOUNT}",
    f"/MediaBrowser/users?userId={ACCOUNT}",
    f"/%55sers/{ACCOUNT}",
)
OPEN_POSTS = (
    "/Users/AuthenticateByName",
    "/Users/AuthenticateWithQuickConnect",
    "/Users/ForgotPassword",
    "/Users/ForgotPassword/Pin",
    f"/Users/Password?userId={ACCOUNT}",
    f"/Users/Configuration?userId={ACCOUNT}",
    f"/Users/{ACCOUNT}/Configuration",
    f"/Playlists/{ACCOUNT}/Users/{ACCOUNT}",
    "/Sessions/Playing",
)
UPWARD_PATHS = (
    "/a/../Users",
    "/a%2Fb/../Users",
    "/a%2Fb/%2E%2e/Users",
    "/web#/../Users",
    "/Users/a/..",
)
ELEVATED_ROUTES = {"/Auth/Providers": {"administrator": 200, "user": 403, None: 401}}
PASSED = 200
SERVER_RULE = re.compile(
    r'^if \(\$request_uri ~\* "(.+)"\) \{\s*return (\d+);\s*\}', re.MULTILINE
)
LOCATION = re.compile(
    r"^location\s+([^\n]+?)\s*\{((?:[^{}]|\{[^{}]*\})*)\}", re.MULTILINE
)
METHOD_RULE = re.compile(r"if \(\$request_method != (\w+)\) \{\s*return (\d+);\s*\}")


def _lookup(kind: str, *args: object, **kwargs: object) -> object:
    if kind == "proxy_pass":
        tail = kwargs["tail"]
        return f"proxy_pass http://up{'$request_uri' if tail == 'request' else tail};"
    if kind == "config":
        return args[2]
    if kind == "crawlers":
        return {"active": False}
    raise AssertionError(f"unexpected lookup({kind!r}, ...)")


def fragment() -> str:
    """
    Returns:
        The rendered vhost extra the role hands svc-stack, empty without one.
    """
    server = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_SERVER), default_if_missing={})
    extra = server.get("vhosts", {}).get("default", {}).get("extra_template")
    if extra is None:
        return ""
    environment = Environment(
        loader=ChoiceLoader(
            [DictLoader(STUBBED_INCLUDES), FileSystemLoader(str(PROJECT_ROOT))]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        keep_trailing_newline=True,
    )
    environment.filters["bool"] = bool
    environment.filters["entity_name"] = lambda value: value.rsplit("-", 1)[-1]
    return environment.get_template(f"roles/{ROLE}/templates/{extra}").render(
        application_id=ROLE, http_port=8088, lookup=_lookup
    )


def answer(text: str, method: str, target: str, account: str | None) -> int:
    """
    Args:
        text: the rendered vhost extra.
        method: the HTTP method.
        target: the raw request target, as ``$request_uri`` holds it.
        account: ``administrator``, ``user`` or None for a guest.

    Returns:
        The status the proxy answers with, ``PASSED`` once it hands the request
        to Jellyfin.
    """
    for pattern, status in SERVER_RULE.findall(text):
        if re.search(pattern, target, re.IGNORECASE):
            return int(status)
    locations = dict(LOCATION.findall(text))
    path = unquote(re.split(r"[?#]", target)[0])
    resolved = posixpath.normpath(path) + ("/" if path.endswith("/") else "")
    for matcher, body in locations.items():
        if not matcher.startswith("~* ") or not re.search(
            matcher.removeprefix("~* "), resolved, re.IGNORECASE
        ):
            continue
        check = re.search(r"^\s*auth_request (\S+);", body, re.MULTILINE)
        if check is None:
            return PASSED
        gate = locations[f"= {check.group(1)}"]
        for expected, status in METHOD_RULE.findall(gate):
            if method != expected:
                return PASSED if status.startswith("2") else int(status)
        upstream = re.search(r"proxy_pass http://up(\S+);", gate)
        assert upstream is not None
        return ELEVATED_ROUTES[upstream.group(1)][account]
    return PASSED


class TestAccountUpdate(unittest.TestCase):
    def setUp(self) -> None:
        self.text = fragment()

    def test_only_an_administrator_updates_an_account(self) -> None:
        for target in ACCOUNT_UPDATES:
            for account, status in (
                ("administrator", PASSED),
                ("user", 403),
                (None, 401),
            ):
                with self.subTest(target=target, account=account):
                    self.assertEqual(status, answer(self.text, "POST", target, account))

    def test_a_path_that_leads_upwards_is_refused(self) -> None:
        for target in UPWARD_PATHS:
            with self.subTest(target=target):
                self.assertEqual(400, answer(self.text, "POST", target, "user"))

    def test_reading_accounts_stays_open(self) -> None:
        for method in ("GET", "HEAD", "OPTIONS"):
            for target in ACCOUNT_UPDATES:
                with self.subTest(method=method, target=target):
                    self.assertEqual(PASSED, answer(self.text, method, target, "user"))

    def test_sign_in_and_own_settings_stay_open(self) -> None:
        for target in (*OPEN_POSTS, "/Items?name=a/../b"):
            with self.subTest(target=target):
                self.assertEqual(PASSED, answer(self.text, "POST", target, "user"))


if __name__ == "__main__":
    unittest.main()
