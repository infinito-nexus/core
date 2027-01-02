# covers: roles/web-app-jellyfin/** roles/sys-svc-proxy/templates/location/html.conf.j2
from __future__ import annotations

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
HEADERS = "roles/sys-svc-proxy/templates/headers/"
STUBBED_INCLUDES = {
    f"{HEADERS}{name}.conf.j2": f"{name};\n"
    for name in (
        "identity_request_strips",
        "content_security_policy",
        "access_control_allow",
        "forwarded",
        "upstream_strips",
    )
}
REFUSED = re.compile(
    r'^if \(\$(?P<variable>request_uri|uri) ~\* "(?P<pattern>.+)"\) \{\n  return 400;\n\}$',
    re.MULTILINE,
)
LOCATION = re.compile(
    r"^location ~\* (?P<path>\S+)\n\{\n(?P<body>.*?)(?=^location |\Z)",
    re.MULTILINE | re.DOTALL,
)


def _lookup(kind: str, *args: object, **_kwargs: object) -> object:
    if kind == "proxy_pass":
        return "proxy_pass http://jellyfin;"
    if kind == "config":
        return args[2]
    if kind == "crawlers":
        return {"active": False}
    raise AssertionError(f"unexpected lookup({kind!r}, ...)")


def rendered() -> str:
    """
    Returns:
        What the role adds to its vhost.
    """
    extra = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_SERVER))["vhosts"]["default"][
        "extra_template"
    ]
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
        application_id=ROLE, http_port=8096, lookup=_lookup
    )


def locations() -> dict[str, str]:
    """
    Returns:
        The body of every location the role adds to its vhost, by its path pattern.
    """
    return {found["path"]: found["body"] for found in LOCATION.finditer(rendered())}


def body_for(path: str) -> str | None:
    """
    Args:
        path: the path of a request.

    Returns:
        The body of the first location that takes it, None when only the vhost's own does.
    """
    for pattern, body in locations().items():
        if re.search(pattern, path, re.IGNORECASE):
            return body
    return None


def refused(uri: str) -> bool:
    """
    Args:
        uri: path and query as the client sends them.

    Returns:
        Whether the vhost answers 400 before it picks a location.
    """
    seen = {"request_uri": uri, "uri": unquote(uri.split("?", 1)[0])}
    return any(
        re.search(found["pattern"], seen[found["variable"]], re.IGNORECASE)
        for found in REFUSED.finditer(rendered())
    )


class TestPasswordSignInPassesTheGuard(unittest.TestCase):
    def test_every_spelling_of_the_sign_in_path_is_guarded(self) -> None:
        for path in (
            "/Users/AuthenticateByName",
            "/users/authenticatebyname",
            "/Users/AuthenticateByName/",
            "/emby/Users/AuthenticateByName",
            "/MediaBrowser/users/AuthenticateByName",
        ):
            with self.subTest(path=path):
                self.assertIn("access_by_lua_block", body_for(path) or "")

    def test_the_old_sign_in_by_id_and_the_setup_wizard_are_closed(self) -> None:
        for path in (
            "/Users/0f1e/Authenticate",
            "/emby/users/0f1e/authenticate/",
            "/Startup/User",
            "/startup/configuration",
            "/emby/Startup/Complete",
        ):
            with self.subTest(path=path):
                body = body_for(path) or ""
                self.assertRegex(body, r"(?m)^\s*return 403;$")
                self.assertNotIn("access_by_lua_block", body)

    def test_a_path_nginx_and_jellyfin_resolve_differently_is_refused(self) -> None:
        for uri in (
            "/Users/AuthenticateByName//..",
            "/Users/AuthenticateByName/x%2Fy/..?a=b",
            "/Users/AuthenticateByName//%2E%2e/",
            "/Users/AuthenticateByName/x%2Fy/.%2e/.",
            "/Startup/User//..",
            "/emby/Users/Authenticate%2542yName",
            "/MediaBrowser/Startup%252FUser",
            "//emby/%2553tartup/User",
        ):
            with self.subTest(uri=uri):
                self.assertTrue(refused(uri))

    def test_every_other_path_is_served(self) -> None:
        for uri in (
            "/web/main.bundle.js?path=/../",
            "/Items/0f1e/Images/..hidden",
            "/.well-known/x",
            "/Genres/100%25%20Jazz",
            "/emby/Genres/Free%20Jazz?name=100%25",
        ):
            with self.subTest(uri=uri):
                self.assertFalse(refused(uri))

    def test_the_other_ways_in_stay_open(self) -> None:
        for path in (
            "/Users/AuthenticateWithQuickConnect",
            "/Users/Public",
            "/sso/OID/start/Keycloak",
            "/web/index.html",
        ):
            with self.subTest(path=path):
                self.assertIsNone(body_for(path))


if __name__ == "__main__":
    unittest.main()
