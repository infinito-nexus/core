from __future__ import annotations

import posixpath
import re
import unittest
from urllib.parse import unquote

from tests.utils.nginx_access import (
    ACCESS_REQUEST_URL,
    REFUSAL_PAGE,
    error_page_target,
    locations,
    render,
    select,
    server_scope,
    stub_lookup,
)
from utils import PROJECT_ROOT
from utils.access.routes import vhost_plan
from utils.cache.files import read_text

HTML = "roles/sys-svc-proxy/templates/location/html.conf.j2"
SLOT = "roles/sys-svc-proxy/templates/access/vhost.conf.j2"
GEO = "roles/sys-svc-webserver-core/templates/access.conf.j2"
_DECLARED = re.compile(r"^(?:geo|map) .*\$(\w+) \{$", re.MULTILINE)
_ASSIGNED = re.compile(r"^\s*(?:set|set_by_lua_block) \$(\w+)", re.MULTILINE)
FOLLOWING = "roles/web-app-keycloak/templates/sso_proxy/following_directives.conf.j2"
NARROWED = {"public": ["lan"], "internal": ["mesh", "docker"], "administrator": ["any"]}
NARROWED_ADMIN = {
    "public": ["any"],
    "internal": ["mesh", "docker"],
    "administrator": ["lan"],
}
ROOTED_CLASSES = {
    "public": ["any"],
    "internal": ["mesh", "docker"],
    "administrator": ["any"],
    "ops": ["lan"],
}
ROOTED = {
    "paths": {
        "api": {"location": "/", "class": "internal"},
        "ui": {"location": "^~ /ui/", "class": "public"},
        "admin": {"location": "^~ /admin/", "class": "ops"},
        "keys": {"location": "^~ /key/", "class": "internal"},
    }
}
ROUTES = {
    "paths": {
        "api": {"location": "^~ /api/", "class": "internal"},
        "console": {
            "location": "^~ /console/",
            "class": "administrator",
            "vhost": "admin",
        },
        "legacy": {"location": "^~ /legacy/", "class": "internal", "enabled": "false"},
    }
}
RESTRICTED = [
    {
        "auth_uri": "/oauth2/auth/editor",
        "location": "/edit",
        "groups": ["/roles/web-app-example/editor"],
    }
]


def gated_location(overrides=None, **variables) -> list[str]:
    """
    Args:
        overrides: template path mapped to replacement text.
        variables: further template variables.

    Returns:
        The directives of an SSO-gated route location guarded by ``internal``.
    """
    rendered = render(
        HTML,
        stub_lookup(gated=True, restricted=RESTRICTED),
        overrides,
        location="^~ /api/",
        access_class="internal",
        sso_proxy_enabled=True,
        **variables,
    )
    return locations(rendered)["^~ /api/"]


def rbac_gated_location(overrides=None) -> list[str]:
    return gated_location(
        overrides,
        sso_proxy_auth_uri="/oauth2/auth/editor",
        group_names=["web-svc-access-request"],
    )


def refusal_pages_are_distinct(directives: list[str]) -> bool:
    """
    Args:
        directives: the directive lines of the location.

    Returns:
        Whether the location shows the IP refusal and the RBAC refusal apart.
    """
    return (
        error_page_target(directives, 418) == REFUSAL_PAGE
        and error_page_target(directives, 403) != REFUSAL_PAGE
    )


def slot(classes=None, routes=None, gated=False, vhost="default") -> str:
    return render(
        SLOT,
        stub_lookup(classes=classes, routes=routes, gated=gated),
        front_proxy_vhost={"key": vhost},
    )


class TestGuardedLocation(unittest.TestCase):
    def test_the_guard_precedes_auth_request(self) -> None:
        directives = gated_location()
        self.assertEqual(directives[0], "if ($access_internal = 0) { return 418; }")
        self.assertLess(
            0,
            next(i for i, d in enumerate(directives) if d.startswith("auth_request ")),
        )

    def test_a_gated_location_resolves_the_refusal_page(self) -> None:
        self.assertEqual(error_page_target(gated_location(), 418), REFUSAL_PAGE)

    def test_the_rbac_refusal_keeps_the_access_request_link(self) -> None:
        directives = rbac_gated_location()
        self.assertTrue(
            error_page_target(directives, 403).startswith(ACCESS_REQUEST_URL)
        )
        self.assertTrue(refusal_pages_are_distinct(directives))

    def test_the_slot_check_catches_a_dropped_refusal_line(self) -> None:
        source = read_text(str(PROJECT_ROOT / FOLLOWING))
        broken = source.replace(f"error_page 418 =403 {REFUSAL_PAGE};\n", "")
        self.assertNotEqual(broken, source)
        self.assertNotEqual(
            error_page_target(gated_location({FOLLOWING: broken}), 418), REFUSAL_PAGE
        )

    def test_the_slot_check_catches_a_refusal_sent_to_the_access_request_page(
        self,
    ) -> None:
        source = read_text(str(PROJECT_ROOT / FOLLOWING))
        broken = source.replace(f"=403 {REFUSAL_PAGE}", f"=403 {ACCESS_REQUEST_URL}")
        self.assertNotEqual(broken, source)
        self.assertFalse(
            refusal_pages_are_distinct(rbac_gated_location({FOLLOWING: broken}))
        )

    def test_an_open_location_carries_its_own_refusal_page(self) -> None:
        rendered = render(
            HTML, stub_lookup(), location="^~ /api/", access_class="internal"
        )
        directives = locations(rendered)["^~ /api/"]
        self.assertEqual(directives[0], "if ($access_internal = 0) { return 418; }")
        self.assertEqual(error_page_target(directives, 418), REFUSAL_PAGE)


class TestProxySlot(unittest.TestCase):
    def test_an_open_vhost_renders_no_guard(self) -> None:
        rendered = slot()
        self.assertNotIn("return 418", rendered)
        self.assertNotIn("if ($access_", rendered)
        self.assertEqual(locations(rendered), {})

    def test_a_narrowed_public_guards_the_server(self) -> None:
        scope = server_scope(slot(classes=NARROWED))
        self.assertTrue(
            any(
                line.startswith("set $") and line.endswith(" $access_public;")
                for line in scope
            )
        )
        self.assertIn("return 418;", scope)
        self.assertEqual(error_page_target(scope, 418), REFUSAL_PAGE)
        self.assertIn(f"= {REFUSAL_PAGE}", locations(slot(classes=NARROWED)))

    def test_no_class_name_reaches_a_variable_the_slot_assigns(self) -> None:
        classes = {**NARROWED, "server_guard": ["lan"], "refused_language": ["lan"]}
        lookup = stub_lookup(classes=classes, routes=ROUTES)
        declared = set(
            _DECLARED.findall(
                render(
                    GEO,
                    lookup,
                    ACCESS_EDGE_HOST="edge-1",
                    hostvars={"edge-1": {"ACCESS_ONION_ENABLED": False}},
                )
            )
        )
        assigned = set(
            _ASSIGNED.findall(
                render(SLOT, lookup, front_proxy_vhost={"key": "default"})
            )
        )
        self.assertLessEqual(
            {"access_server_guard", "access_refused_language"}, declared
        )
        self.assertTrue(assigned)
        self.assertEqual(assigned & declared, set())

    def test_a_route_renders_its_own_guarded_location(self) -> None:
        found = locations(slot(routes=ROUTES))
        self.assertEqual(
            found["^~ /api/"][0], "if ($access_internal = 0) { return 418; }"
        )
        self.assertIn(f"= {REFUSAL_PAGE}", found)
        self.assertNotIn("return 418;", server_scope(slot(routes=ROUTES)))

    def test_a_route_location_carries_the_sso_gate_of_its_vhost(self) -> None:
        gated = locations(slot(routes=ROUTES, gated=True))["^~ /api/"]
        open_ = locations(slot(routes=ROUTES, gated=False))["^~ /api/"]
        self.assertTrue(any(d.startswith("auth_request ") for d in gated))
        self.assertFalse(any(d.startswith("auth_request ") for d in open_))

    def test_a_route_bound_elsewhere_renders_nothing(self) -> None:
        default = locations(slot(classes=NARROWED_ADMIN, routes=ROUTES))
        self.assertNotIn("^~ /console/", default)
        self.assertNotIn("^~ /legacy/", default)
        admin = locations(slot(classes=NARROWED_ADMIN, routes=ROUTES, vhost="admin"))
        self.assertIn("^~ /console/", admin)
        self.assertEqual(
            admin["^~ /console/"][0], "if ($access_administrator = 0) { return 418; }"
        )

    def test_a_route_as_wide_as_the_root_renders_nothing(self) -> None:
        self.assertNotIn("^~ /console/", locations(slot(routes=ROUTES, vhost="admin")))

    def test_a_redirect_vhost_renders_no_route(self) -> None:
        for redirect, expected in ((True, False), (False, True)):
            with self.subTest(redirect=redirect):
                rendered = render(
                    SLOT,
                    stub_lookup(routes=ROUTES),
                    front_proxy_vhost={"key": "default"},
                    access_plan=vhost_plan(ROUTES, "default", ["public"], redirect),
                )
                self.assertEqual("^~ /api/" in locations(rendered), expected)


class TestRootRoute(unittest.TestCase):
    def test_a_root_route_guards_the_root_and_carves_out_wider_routes(self) -> None:
        plan = vhost_plan(ROOTED, None, ["public", "administrator"], False)
        self.assertEqual(plan["root"], "internal")
        self.assertEqual(
            {route["name"]: route["class"] for route in plan["locations"]},
            {"ui": "", "admin": "ops"},
        )
        root = locations(
            render(HTML, stub_lookup(), location="/", access_class=plan["root"])
        )["/"]
        self.assertEqual(root[0], "if ($access_internal = 0) { return 418; }")
        ui = locations(slot(routes=ROOTED, classes=ROOTED_CLASSES, vhost=""))["^~ /ui/"]
        self.assertFalse([line for line in ui if "$access_" in line])

    def test_a_route_as_narrow_as_the_root_adds_no_location(self) -> None:
        narrowed = {
            "paths": {
                **ROOTED["paths"],
                "ui": {**ROOTED["paths"]["ui"], "class": "internal"},
            }
        }
        plan = vhost_plan(narrowed, None, ["public", "administrator"], False)
        self.assertNotIn("ui", [route["name"] for route in plan["locations"]])


def rejected(rendered: str, request_uri: str) -> bool:
    """
    Args:
        rendered: the rendered slot.
        request_uri: ``$request_uri`` as the client sent it.

    Returns:
        Whether the server scope answers the raw request URI with 400.
    """
    for line in server_scope(rendered):
        found = re.match(r'if \(\$request_uri ~\* "(.+)"\) \{$', line)
        if found and re.search(found.group(1), request_uri, re.IGNORECASE):
            return True
    return False


def nginx_path(request_uri: str) -> str:
    """
    Args:
        request_uri: the raw request path.

    Returns:
        The ``$uri`` nginx matches locations on: decoded, slashes merged,
        dots resolved.
    """
    path = re.sub(r"/+", "/", unquote(request_uri.split("?", 1)[0]))
    resolved = posixpath.normpath(path)
    return resolved + "/" if path.endswith("/") and resolved != "/" else resolved


class TestPathTricks(unittest.TestCase):
    TRICKS = (
        "//console/",
        "/x/../console/",
        "/%63onsole/",
        "/.%2Fconsole/",
        "/./console/",
    )
    PARAMS = ("/;/admin/", "/%3B/admin/", "/%3b/admin/", "/x;y=1/admin/")

    def test_normalised_tricks_reach_the_narrowed_route(self) -> None:
        found = locations(slot(classes=NARROWED_ADMIN, routes=ROUTES, vhost="admin"))
        for trick in self.TRICKS:
            with self.subTest(trick=trick):
                selected = select(["/", *found], nginx_path(trick))
                self.assertEqual(selected, "^~ /console/")

    def test_a_path_parameter_is_rejected_where_routes_render(self) -> None:
        rendered = slot(classes=NARROWED_ADMIN, routes=ROUTES, vhost="admin")
        for request_uri in self.PARAMS:
            with self.subTest(request_uri=request_uri):
                self.assertTrue(rejected(rendered, request_uri))
        self.assertFalse(rejected(rendered, "/console/?a=1;b=2"))
        self.assertFalse(rejected(rendered, "/console/"))

    def test_an_open_vhost_keeps_its_path_parameters(self) -> None:
        self.assertFalse(rejected(slot(), "/;/admin/"))


MCP = "roles/sys-svc-proxy/templates/mcp/vhost.conf.j2"
WS = "roles/sys-svc-proxy/templates/location/ws.conf.j2"
MCP_CONFIG = {
    "mcp.endpoint.path": "/mcp",
    "mcp.adapter.upstream_path": "",
    "mcp.exposure": "public",
    "mcp.enabled": True,
    "mcp.limits": {
        "request_bytes": "1m",
        "timeout_seconds": 30,
        "stream_seconds": 300,
        "concurrent_requests": 4,
    },
}


def first_guard(template: str, matcher: str, **variables) -> list[str]:
    """
    Args:
        template: the template path.
        matcher: the location matcher it renders.
        variables: the template variables, ``access_class`` among them.
    """
    lookup = stub_lookup(config=MCP_CONFIG)
    found = locations(render(template, lookup, **variables))[matcher]
    return [line for line in found if "$access_" in line]


class TestRootGuardReachesSideLocations(unittest.TestCase):
    def test_the_root_class_guards_the_websocket_and_mcp_locations(self) -> None:
        for template, matcher, extra in (
            (
                WS,
                "/ws",
                {"webserver_websocket_location": "/ws", "websocket_port": 8081},
            ),
            (MCP, "/mcp", {}),
        ):
            with self.subTest(template=template):
                self.assertEqual(
                    first_guard(template, matcher, access_class="internal", **extra),
                    ["if ($access_internal = 0) { return 418; }"],
                )
                self.assertEqual(first_guard(template, matcher, **extra), [])


if __name__ == "__main__":
    unittest.main()
