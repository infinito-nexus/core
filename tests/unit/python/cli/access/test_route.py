from __future__ import annotations

import unittest

from ._inventory import EDGE_HOSTS, AccessInventory


class TestRouteVerb(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = AccessInventory()
        self.addCleanup(self.inventory.close)

    def test_route_writes_only_the_class_of_the_route(self) -> None:
        code, _, _ = self.inventory.run(
            "route", "web-app-keycloak", "admin", "internal"
        )
        self.assertEqual(code, 0)
        for host in EDGE_HOSTS:
            with self.subTest(host=host):
                application = self.inventory.document(host)["applications"][
                    "web-app-keycloak"
                ]
                self.assertEqual(
                    application["routes"], {"paths": {"admin": {"class": "internal"}}}
                )
                self.assertEqual(
                    application["services"], {"keycloak": {"enabled": True}}
                )
                self.assertNotIn("ACCESS_CLASSES", self.inventory.document(host))

    def test_route_refuses_an_unknown_role(self) -> None:
        before = self.inventory.snapshot()
        code, _, _ = self.inventory.run(
            "route", "web-app-nonexistent", "admin", "internal"
        )
        self.assertEqual(code, 1)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_route_refuses_an_undeclared_route(self) -> None:
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run(
            "route", "web-app-keycloak", "console", "internal"
        )
        self.assertEqual(code, 1)
        self.assertIn("console", err)
        self.assertEqual(self.inventory.snapshot(), before)

    def inherit_applications(self, own: bool = False) -> None:
        """
        Args:
            own: whether the edge host_vars keep their own ``applications``.
        """
        group_vars = self.inventory.root / "group_vars"
        group_vars.mkdir()
        (group_vars / "all.yml").write_text(
            "applications:\n  web-app-keycloak:\n    services:\n"
            "      keycloak:\n        enabled: true\n",
            encoding="utf-8",
        )
        if own:
            return
        for host in EDGE_HOSTS:
            (self.inventory.host_vars / f"{host}.yml").write_text(
                "unrelated: 1\n", encoding="utf-8"
            )

    def test_route_writes_where_the_host_vars_own_applications(self) -> None:
        self.inherit_applications(own=True)
        code, _, _ = self.inventory.run(
            "route", "web-app-keycloak", "admin", "internal"
        )
        self.assertEqual(code, 0)

    def test_route_refuses_to_shadow_inherited_applications(self) -> None:
        self.inherit_applications()
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run(
            "route", "web-app-keycloak", "admin", "internal"
        )
        self.assertEqual(code, 1)
        self.assertIn("applications is set outside <host>.yml", err)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_inherited_applications_leave_other_verbs_writable(self) -> None:
        self.inherit_applications()
        code, _, _ = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 0)

    def test_route_refuses_an_unknown_class(self) -> None:
        before = self.inventory.snapshot()
        code, _, _ = self.inventory.run("route", "web-app-keycloak", "admin", "ops")
        self.assertEqual(code, 1)
        self.assertEqual(self.inventory.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
