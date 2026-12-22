from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from plugins.lookup import access_admits, access_classes, access_routes
from tests.utils.nginx_access import SOURCES
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_ROUTES

from . import PROJECT_ROOT

KEYCLOAK_ROUTES = load_yaml(
    PROJECT_ROOT / "roles/web-app-keycloak" / ROLE_FILE_META_ROUTES
)
DEFAULTS = {"public": ["any"], "internal": ["mesh", "docker"], "administrator": ["any"]}
NARROWED_ADMIN = {**DEFAULTS, "administrator": ["mesh"]}


def patched_get(routes=None):
    answers = {"access_sources": [SOURCES], "config": [routes or {}]}

    def get(name, **_kwargs):
        plugin = mock.Mock()
        plugin.run.return_value = answers[name]
        return plugin

    return get


def run(module, terms, classes=None, routes=None, play=None, **kwargs):
    lookup = module.LookupModule()
    lookup._templar = None
    lookup._loader = None
    with mock.patch.object(
        access_classes.lookup_loader, "get", side_effect=patched_get(routes)
    ):
        return lookup.run(
            terms,
            variables={"ACCESS_CLASSES": classes or DEFAULTS, **(play or {})},
            **kwargs,
        )[0]


def split_play(edge_classes: dict) -> dict:
    """
    Args:
        edge_classes: ``ACCESS_CLASSES`` in the edge host's host_vars.
    """
    return {
        "inventory_hostname": "app-1",
        "ACCESS_EDGE_HOST": "edge-1",
        "hostvars": {"edge-1": {"ACCESS_CLASSES": edge_classes}},
    }


def variant_two_routes() -> dict:
    return {
        "paths": {
            **KEYCLOAK_ROUTES["paths"],
            "admin": {**KEYCLOAK_ROUTES["paths"]["admin"], "class": "internal"},
        }
    }


class TestAccessLookups(unittest.TestCase):
    def test_the_classes_lookup_fails_the_render_on_a_bad_class(self) -> None:
        self.assertTrue(run(access_classes, [])["public"]["any"])
        with self.assertRaisesRegex(AnsibleError, "ACCESS_CLASSES.administrator"):
            run(access_classes, [], {"public": ["any"], "internal": ["mesh"]})

    def test_the_routes_lookup_renders_only_narrowed_routes(self) -> None:
        default = run(
            access_routes, ["web-app-keycloak", "default"], routes=KEYCLOAK_ROUTES
        )
        self.assertEqual(default["locations"], [])
        narrowed = run(
            access_routes,
            ["web-app-keycloak", "default"],
            NARROWED_ADMIN,
            KEYCLOAK_ROUTES,
        )
        self.assertIn("admin", [route["name"] for route in narrowed["locations"]])
        redirect = run(
            access_routes,
            ["web-app-keycloak", "default"],
            NARROWED_ADMIN,
            KEYCLOAK_ROUTES,
            redirect=True,
        )
        self.assertEqual(redirect["locations"], [])

    def test_an_app_host_renders_the_edge_host_narrowing(self) -> None:
        split = run(
            access_routes,
            ["web-app-keycloak", "default"],
            routes=KEYCLOAK_ROUTES,
            play=split_play(NARROWED_ADMIN),
        )
        self.assertIn("admin", [route["name"] for route in split["locations"]])
        unsplit = run(
            access_routes,
            ["web-app-keycloak", "default"],
            routes=KEYCLOAK_ROUTES,
            play={**split_play(NARROWED_ADMIN), "inventory_hostname": "edge-1"},
        )
        self.assertEqual(unsplit["locations"], [])

    def test_variant_two_admits_the_docker_runner_and_refuses_the_onion_runner(
        self,
    ) -> None:
        routes = variant_two_routes()
        docker = run(
            access_admits, ["web-app-keycloak", "admin", "docker"], None, routes
        )
        tor = run(access_admits, ["web-app-keycloak", "admin", "tor"], None, routes)
        self.assertTrue(docker)
        self.assertFalse(tor)

    def test_the_default_admin_class_admits_every_runner(self) -> None:
        for source in ("docker", "tor", "lan", "mesh"):
            with self.subTest(source=source):
                self.assertTrue(
                    run(
                        access_admits,
                        ["web-app-keycloak", "admin", source],
                        routes=KEYCLOAK_ROUTES,
                    )
                )

    def test_an_undeclared_route_or_source_fails_the_admits_lookup(self) -> None:
        for terms in (
            ["web-app-keycloak", "console", "docker"],
            ["web-app-keycloak", "admin", "office"],
        ):
            with self.subTest(terms=terms), self.assertRaises(AnsibleError):
                run(access_admits, terms, routes=KEYCLOAK_ROUTES)

    def test_a_route_naming_an_unknown_class_fails_with_its_name(self) -> None:
        routes = {
            "paths": {
                **KEYCLOAK_ROUTES["paths"],
                "admin": {**KEYCLOAK_ROUTES["paths"]["admin"], "class": "ops"},
            }
        }
        with self.assertRaises(AnsibleError) as raised:
            run(access_admits, ["web-app-keycloak", "admin", "docker"], routes=routes)
        self.assertIn("web-app-keycloak", str(raised.exception))
        self.assertIn("'admin'", str(raised.exception))
        self.assertIn("'ops'", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
