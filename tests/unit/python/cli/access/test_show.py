from __future__ import annotations

import unittest

from ._inventory import AccessInventory


class TestShowVerb(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = AccessInventory()
        self.addCleanup(self.inventory.close)

    def test_show_prints_the_effective_cidrs_and_routes(self) -> None:
        self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.inventory.run("class", "administrator", "--add", "office")
        self.inventory.run("class", "administrator", "--remove", "any")
        self.inventory.run("route", "web-app-keycloak", "master_realm", "internal")
        before = self.inventory.snapshot()
        code, out, _ = self.inventory.run("show", "--role", "web-app-keycloak")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        administrator = next(
            line for line in lines if line.startswith("class administrator:")
        )
        self.assertIn("10.200.0.0/24", administrator)
        self.assertNotIn("0.0.0.0/0", administrator)
        self.assertIn("route web-app-keycloak admin: ^~ /admin -> administrator", lines)
        self.assertIn(
            "route web-app-keycloak master_realm: ^~ /realms/master/ -> internal", lines
        )
        self.assertFalse(
            [line for line in lines if line.startswith("route web-app-litellm")]
        )
        self.assertEqual(before, self.inventory.snapshot())

    def test_show_writes_nothing(self) -> None:
        before = self.inventory.snapshot()
        self.inventory.run("show")
        self.assertEqual(self.inventory.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
