from __future__ import annotations

import unittest

from utils.access.edge import (
    edge_route_class,
    edge_routes,
    edge_variables,
    shadows,
)

DEFAULT_CLASSES = {
    "public": ["any"],
    "internal": ["mesh", "docker"],
    "administrator": ["any"],
}
NARROWED = {**DEFAULT_CLASSES, "administrator": ["mesh"]}
ROUTES = {"paths": {"admin": {"location": "^~ /admin", "class": "administrator"}}}


def play(host: str, edge_vars: dict, edge: str | None = "edge-1") -> dict:
    variables = {
        "inventory_hostname": host,
        "ACCESS_CLASSES": DEFAULT_CLASSES,
        "hostvars": {
            "edge-1": edge_vars,
            "edge-2": {"ACCESS_CLASSES": {**DEFAULT_CLASSES, "public": ["lan"]}},
            "app-1": {"ACCESS_CLASSES": DEFAULT_CLASSES},
        },
    }
    if edge is not None:
        variables["ACCESS_EDGE_HOST"] = edge
    return variables


def admin_class(klass: str) -> dict:
    return {
        "applications": {
            "web-app-keycloak": {"routes": {"paths": {"admin": {"class": klass}}}}
        }
    }


class TestEdge(unittest.TestCase):
    def test_an_app_host_reads_the_edge_host_settings(self) -> None:
        edge_vars = {"ACCESS_CLASSES": NARROWED}
        self.assertEqual(
            edge_variables(play("app-1", edge_vars))["ACCESS_CLASSES"], NARROWED
        )

    def test_the_edge_reads_its_own_settings(self) -> None:
        own = play("edge-1", {"ACCESS_CLASSES": NARROWED})
        self.assertIs(edge_variables(own), own)

    def test_an_overridden_edge_host_moves_the_lookups(self) -> None:
        moved = play("app-1", {"ACCESS_CLASSES": NARROWED}, edge="edge-2")
        self.assertEqual(edge_variables(moved)["ACCESS_CLASSES"]["public"], ["lan"])
        unset = play("app-1", {"ACCESS_CLASSES": NARROWED}, edge=None)
        self.assertIs(edge_variables(unset), unset)

    def test_route_class_overrides_of_the_edge_reach_the_app_host(self) -> None:
        edge_vars = admin_class("internal")
        routes = edge_routes(play("app-1", edge_vars), "web-app-keycloak", ROUTES)
        self.assertEqual(routes["paths"]["admin"]["class"], "internal")
        self.assertEqual(routes["paths"]["admin"]["location"], "^~ /admin")
        self.assertEqual(
            edge_routes(play("edge-1", edge_vars), "web-app-keycloak", ROUTES), ROUTES
        )

    def test_the_route_class_is_the_edge_host_decision(self) -> None:
        self.assertEqual(
            edge_route_class(
                ROUTES, admin_class("internal"), "web-app-keycloak", "admin"
            ),
            "internal",
        )
        self.assertEqual(
            edge_route_class(ROUTES, {}, "web-app-keycloak", "admin"), "administrator"
        )

    def test_a_host_narrowing_beside_the_edge_is_a_shadow(self) -> None:
        hostvars = {
            "edge-1": {"ACCESS_CLASSES": DEFAULT_CLASSES},
            "app-1": {"ACCESS_CLASSES": NARROWED},
        }
        self.assertEqual(
            shadows(["edge-1", "app-1"], hostvars, "edge-1", False),
            ["app-1: ACCESS_CLASSES"],
        )

    def test_a_host_with_the_default_or_the_edge_value_is_no_shadow(self) -> None:
        for app_value in (DEFAULT_CLASSES, NARROWED):
            with self.subTest(app_value=app_value):
                hostvars = {
                    "edge-1": {"ACCESS_CLASSES": NARROWED},
                    "app-1": {"ACCESS_CLASSES": app_value},
                }
                self.assertEqual(
                    shadows(["edge-1", "app-1"], hostvars, "edge-1", False), []
                )

    def test_a_restated_shipped_route_class_is_no_shadow(self) -> None:
        hostvars = {"edge-1": {}, "app-1": admin_class("administrator")}
        self.assertEqual(shadows(["edge-1", "app-1"], hostvars, "edge-1", False), [])

    def test_a_route_narrowing_beside_the_edge_is_a_shadow(self) -> None:
        hostvars = {"edge-1": {}, "app-1": admin_class("internal")}
        self.assertEqual(
            shadows(["edge-1", "app-1"], hostvars, "edge-1", False), ["app-1: routes"]
        )
        hostvars["edge-1"] = admin_class("internal")
        self.assertEqual(shadows(["edge-1", "app-1"], hostvars, "edge-1", False), [])

    def test_an_onion_switch_off_the_tor_group_is_a_shadow_on_every_host(self) -> None:
        for tor, host in ((True, "edge-1"), (True, "app-1"), (False, "app-1")):
            with self.subTest(tor=tor, host=host):
                hostvars = {
                    name: {"ACCESS_ONION_ENABLED": tor} for name in ("edge-1", "app-1")
                }
                hostvars[host]["ACCESS_ONION_ENABLED"] = not tor
                self.assertEqual(
                    shadows(["app-1"], hostvars, "edge-1", tor),
                    [f"{host}: ACCESS_ONION_ENABLED"],
                )

    def test_an_onion_switch_that_follows_the_tor_group_is_no_shadow(self) -> None:
        for tor in (True, False):
            with self.subTest(tor=tor):
                hostvars = {
                    name: {"ACCESS_ONION_ENABLED": str(tor)}
                    for name in ("edge-1", "app-1")
                }
                self.assertEqual(shadows(["app-1"], hostvars, "edge-1", tor), [])


if __name__ == "__main__":
    unittest.main()
