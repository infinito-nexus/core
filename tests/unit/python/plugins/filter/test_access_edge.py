from __future__ import annotations

import unittest

from plugins.filter.access_edge import access_edge_routes

SHIPPED = {
    "paths": {
        "admin": {"location": "^~ /admin", "class": "administrator"},
        "ui": {"location": "^~ /ui/", "class": "public"},
    }
}
APPLICATIONS = {"web-app-x": {"routes": SHIPPED}, "web-app-y": {"routes": SHIPPED}}


def admin_class(applications: dict, app: str) -> str:
    return applications[app]["routes"]["paths"]["admin"]["class"]


class TestAccessEdgeRoutes(unittest.TestCase):
    def test_the_edge_override_narrows_only_its_own_role(self) -> None:
        edge = {
            "applications": {
                "web-app-x": {"routes": {"paths": {"admin": {"class": "internal"}}}}
            }
        }
        applied = access_edge_routes(APPLICATIONS, edge)
        self.assertEqual(admin_class(applied, "web-app-x"), "internal")
        self.assertEqual(admin_class(applied, "web-app-y"), "administrator")
        self.assertEqual(
            applied["web-app-x"]["routes"]["paths"]["ui"], SHIPPED["paths"]["ui"]
        )

    def test_an_edge_without_overrides_keeps_the_shipped_routes(self) -> None:
        self.assertEqual(access_edge_routes(APPLICATIONS, {}), APPLICATIONS)


if __name__ == "__main__":
    unittest.main()
