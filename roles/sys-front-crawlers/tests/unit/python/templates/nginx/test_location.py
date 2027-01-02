# covers: roles/sys-svc-proxy/templates/location/html.conf.j2 roles/sys-svc-proxy/templates/mcp/vhost.conf.j2
from __future__ import annotations

import re
import unittest
from typing import Any

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT
from utils.roles.entity.name import entity_name

PROXY = "roles/sys-svc-proxy/templates"
SIGN_IN_PROXY = (
    "roles/web-app-keycloak/templates/sso_proxy/following_directives.conf.j2"
)
STUBBED_INCLUDES = {
    SIGN_IN_PROXY: "auth_request /oauth2/auth;",
    f"{PROXY}/headers/identity_request_strips.conf.j2": "",
    f"{PROXY}/headers/content_security_policy.conf.j2": "",
    f"{PROXY}/headers/access_control_allow.conf.j2": "",
    f"{PROXY}/headers/forwarded.conf.j2": "",
    f"{PROXY}/headers/upstream_strips.conf.j2": "",
    f"{PROXY}/mcp/directives.conf.j2": "",
    "roles/sys-front-inj-all/templates/location.lua.j2": "",
}
VISITOR = "/question"
PUBLIC_MCP = {
    "mcp.endpoint.path": "/mcp",
    "mcp.exposure": "public",
    "mcp.enabled": True,
    "mcp.limits": {"request_bytes": 1, "timeout_seconds": 1, "stream_seconds": 1},
}


def location(template: str, active: bool, **variables: Any) -> dict[str, str]:
    """
    Args:
        template: the template that renders one location.
        active: whether the application is protected.
        variables: what the vhost sets for the location.

    Returns:
        Its directives, name to arguments.
    """
    answers = {
        "crawlers": lambda _app: {
            "active": active,
            "addresses": {"visitor": VISITOR},
        },
        "nginx": lambda _path: "/lua/",
        "proxy_pass": lambda *_terms: "proxy_pass http://app;",
        "sso": lambda *_terms: False,
        "config": lambda _app, key, default=None: PUBLIC_MCP.get(key, default),
    }
    environment = Environment(
        loader=ChoiceLoader(
            [DictLoader(STUBBED_INCLUDES), FileSystemLoader(str(PROJECT_ROOT))]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    environment.filters.update(
        bool=bool,
        entity_name=entity_name,
        regex_replace=lambda text, old, new="": re.sub(old, new, text),
    )
    rendered = environment.get_template(template).render(
        application_id="web-app-x",
        http_port=8000,
        lookup=lambda name, *terms, **_options: answers[name](*terms),
        **variables,
    )
    return dict(re.findall(r"^\s*(\w+)\s+([^;{]*);", rendered, re.MULTILINE))


class TestLocation(unittest.TestCase):
    def test_a_protected_application_is_asked_before_the_gate_decides(self) -> None:
        directives = location(f"{PROXY}/location/html.conf.j2", active=True)
        self.assertEqual(directives["auth_request"], VISITOR)
        self.assertEqual(directives["access_by_lua_file"], "/lua/gate.lua")

    def test_other_locations_keep_their_own_guard(self) -> None:
        html = f"{PROXY}/location/html.conf.j2"
        for name, guard, template, active, variables in (
            ("application without protection", None, html, False, {}),
            (
                "location behind the sign-in proxy",
                "/oauth2/auth",
                html,
                True,
                {"sso_proxy_enabled": True},
            ),
            ("machine endpoint", None, f"{PROXY}/mcp/vhost.conf.j2", True, {}),
        ):
            with self.subTest(name):
                directives = location(template, active, **variables)
                self.assertIn("proxy_pass", directives)
                self.assertEqual(directives.get("auth_request"), guard)
                self.assertNotIn("access_by_lua_file", directives)


if __name__ == "__main__":
    unittest.main()
