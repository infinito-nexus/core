from __future__ import annotations

import unittest

from jinja2.nativetypes import NativeEnvironment

from plugins.filter.access_edge import access_edge_route_class
from tests.utils.nginx_access import locations, render, select, stub_lookup
from utils.access.routes import vhost_routes
from utils.cache.yaml import load_yaml
from utils.roles.mapping import (
    ROLE_FILE_META_ROUTES,
    ROLE_FILE_VARS_MAIN,
)

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"
ROUTES = load_yaml(ROLE_DIR / ROLE_FILE_META_ROUTES)
SLOT = "roles/sys-svc-proxy/templates/access/vhost.conf.j2"
VHOST_EXTRA = "roles/web-app-keycloak/templates/nginx/vhost_extra.conf.j2"
PLATFORM_REALM = "infinito"
ADMIN_REALM = "master"
NARROWED_ADMIN = {
    "public": ["any"],
    "internal": ["mesh", "docker"],
    "administrator": ["lan"],
}
STUBBED_EXTRAS = {
    "roles/web-app-keycloak/templates/nginx/helper_iframes.conf.j2": "",
    "roles/web-app-keycloak/templates/nginx/logout_panel.conf.j2": "",
    "roles/web-app-keycloak/templates/nginx/field_lock.conf.j2": "",
}


def realm_routes(routes, platform_realm: str) -> dict:
    """
    Args:
        routes: the role's ``routes`` topic.
        platform_realm: ``OIDC.CLIENT.REALM``.
    """
    oidc = {"CLIENT": {"REALM": platform_realm}, "ADMIN": {"REALM": ADMIN_REALM}}
    env = NativeEnvironment()
    paths = {}
    for name, route in routes["paths"].items():
        evaluated = dict(route)
        if isinstance(route.get("enabled"), str):
            evaluated["enabled"] = env.from_string(route["enabled"]).render(OIDC=oidc)
        paths[name] = evaluated
    return {"paths": paths}


def guards(
    platform_realm: str = PLATFORM_REALM, routes=None, classes=NARROWED_ADMIN
) -> tuple[list[str], dict]:
    rendered = render(
        SLOT,
        stub_lookup(
            classes=classes, routes=realm_routes(routes or ROUTES, platform_realm)
        ),
        front_proxy_vhost={"key": "default"},
    )
    found = locations(rendered)
    return ["/", *found], found


def class_of(
    path: str, platform_realm: str = PLATFORM_REALM, routes=None
) -> str | None:
    matchers, found = guards(platform_realm, routes)
    guard = found.get(select(matchers, path), [""])[0]
    return guard.split("$access_", 1)[1].split()[0] if "$access_" in guard else None


def admin_restricted(classes, edge_vars=None) -> bool:
    """
    Args:
        classes: ``ACCESS_CLASSES``, None for the shipped ones.
        edge_vars: the host_vars of the edge host.
    """
    definition = load_yaml(ROLE_DIR / ROLE_FILE_VARS_MAIN)["KEYCLOAK_ADMIN_RESTRICTED"]
    lookup = stub_lookup(classes=classes, config={"routes": ROUTES})
    env = NativeEnvironment()
    env.filters["access_edge_route_class"] = access_edge_route_class
    return env.from_string(definition).render(
        lookup=lookup,
        application_id="web-app-keycloak",
        ACCESS_EDGE_HOST="edge-1",
        hostvars={"edge-1": edge_vars or {}},
    )


def master_realm_guarded_on_master(routes) -> bool:
    return (
        class_of("/realms/master/protocol/openid-connect/token", ADMIN_REALM, routes)
        is not None
    )


class TestKeycloakAdminRoutes(unittest.TestCase):
    def test_the_role_ships_no_implicit_restriction(self) -> None:
        self.assertFalse(admin_restricted(None))
        self.assertTrue(admin_restricted(NARROWED_ADMIN))

    def test_the_edge_host_route_class_decides_the_restriction(self) -> None:
        narrowed = {
            "applications": {
                "web-app-keycloak": {
                    "routes": {"paths": {"admin": {"class": "internal"}}}
                }
            }
        }
        self.assertTrue(admin_restricted(None, narrowed))
        self.assertFalse(admin_restricted(None, {}))

    def test_the_shipped_classes_render_no_admin_location(self) -> None:
        self.assertEqual(guards(classes=None)[1], {})
        self.assertIn("^~ /admin", guards()[1])

    def test_the_admin_route_covers_console_and_rest_api(self) -> None:
        for path in (
            "/admin",
            "/admin/",
            "/admin/master/console/",
            "/admin/realms/infinito/users",
            "/admin/serverinfo",
        ):
            with self.subTest(path=path):
                self.assertEqual(class_of(path), "administrator")

    def test_the_platform_realm_stays_public(self) -> None:
        for path in (
            f"/realms/{PLATFORM_REALM}/protocol/openid-connect/token",
            f"/realms/{PLATFORM_REALM}/.well-known/openid-configuration",
            f"/realms/{PLATFORM_REALM}/account/",
            "/resources/abc/admin/keycloak.v2/main.js",
        ):
            with self.subTest(path=path):
                self.assertIsNone(class_of(path))
        self.assertEqual(
            class_of("/realms/master/protocol/openid-connect/token"), "administrator"
        )

    def test_the_master_realm_route_exists_only_off_the_master_realm(self) -> None:
        self.assertFalse(master_realm_guarded_on_master(ROUTES))
        names = [
            route["name"]
            for route in vhost_routes(realm_routes(ROUTES, PLATFORM_REALM), "default")
        ]
        self.assertIn("master_realm", names)

    def test_the_master_realm_check_catches_a_dropped_condition(self) -> None:
        unconditional = {
            "paths": {
                name: {key: value for key, value in route.items() if key != "enabled"}
                for name, route in ROUTES["paths"].items()
            }
        }
        self.assertTrue(master_realm_guarded_on_master(unconditional))

    def test_the_root_redirect_follows_the_admin_class(self) -> None:
        for classes, expected in ((None, False), (NARROWED_ADMIN, True)):
            with self.subTest(classes=classes):
                rendered = render(
                    VHOST_EXTRA,
                    stub_lookup(config={"services.keycloak.ports.local.http": 8032}),
                    STUBBED_EXTRAS,
                    KEYCLOAK_ADMIN_RESTRICTED=admin_restricted(classes),
                    KEYCLOAK_LOGOUT_PANEL_ENABLED=False,
                    KEYCLOAK_JAVASCRIPT_ENABLED=False,
                    KEYCLOAK_REALM=PLATFORM_REALM,
                )
                root = locations(rendered).get("= /")
                self.assertEqual(root is not None, expected)
                if expected:
                    self.assertIn(
                        f"return 302 /realms/{PLATFORM_REALM}/account/;", root
                    )


if __name__ == "__main__":
    unittest.main()
