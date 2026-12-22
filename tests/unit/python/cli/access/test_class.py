from __future__ import annotations

import unittest

from cli.access.model import default_classes

from ._inventory import EDGE_HOSTS, AccessInventory


class TestClassVerbs(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = AccessInventory()
        self.addCleanup(self.inventory.close)

    def test_class_add_writes_the_whole_mapping_with_the_source(self) -> None:
        self.inventory.run("source", "add", "office", "10.200.0.0/24")
        code, _, _ = self.inventory.run("class", "administrator", "--add", "office")
        self.assertEqual(code, 0)
        expected = default_classes()
        expected["administrator"] = [*expected["administrator"], "office"]
        for host in EDGE_HOSTS:
            self.assertEqual(self.inventory.document(host)["ACCESS_CLASSES"], expected)

    def test_class_add_refuses_an_unknown_source(self) -> None:
        before = self.inventory.snapshot()
        code, _, _ = self.inventory.run("class", "administrator", "--add", "office")
        self.assertEqual(code, 1)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_class_add_refuses_a_yaml_bool_word(self) -> None:
        before = self.inventory.snapshot()
        for word in ("on", "off", "yes", "no", "true", "false"):
            with self.subTest(word=word):
                code, out, err = self.inventory.run("class", word, "--add", "lan")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("YAML 1.1 bool word", err)
                self.assertEqual(self.inventory.snapshot(), before)

    def test_class_remove_drops_the_source_from_the_class(self) -> None:
        code, _, _ = self.inventory.run("class", "internal", "--remove", "docker")
        self.assertEqual(code, 0)
        self.assertEqual(
            self.inventory.document(EDGE_HOSTS[0])["ACCESS_CLASSES"]["internal"],
            ["mesh"],
        )

    def test_class_remove_refuses_a_class_a_route_still_names(self) -> None:
        self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.inventory.run("class", "ops", "--add", "office")
        self.inventory.run("route", "web-app-keycloak", "admin", "ops")
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("class", "ops", "--remove", "office")
        self.assertEqual(code, 1)
        self.assertIn("web-app-keycloak.admin", err)
        self.assertEqual(self.inventory.snapshot(), before)

    def name_ops_in_a_port_override(self, override: bool) -> None:
        """
        Args:
            override: whether an inventory port override names ``ops``.
        """
        ports = (
            "applications:\n  svc-ai-litellm:\n    routes:\n      ports:\n"
            "        litellm:\n          http: ops\n"
            if override
            else ""
        )
        for host in EDGE_HOSTS:
            (self.inventory.host_vars / f"{host}.yml").write_text(
                "ACCESS_SOURCES:\n  office: 10.200.0.0/24\nACCESS_CLASSES:\n"
                "  public: [any]\n  internal: [mesh, docker]\n"
                "  administrator: [any]\n  ops: [office]\n" + ports,
                encoding="utf-8",
            )

    def test_class_remove_refuses_a_class_a_port_override_names(self) -> None:
        self.name_ops_in_a_port_override(override=True)
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("class", "ops", "--remove", "office")
        self.assertEqual(code, 1)
        self.assertIn("svc-ai-litellm.litellm.http", err)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_class_remove_drops_a_class_no_port_override_names(self) -> None:
        self.name_ops_in_a_port_override(override=False)
        code, _, _ = self.inventory.run("class", "ops", "--remove", "office")
        self.assertEqual(code, 0)
        self.assertNotIn(
            "ops", self.inventory.document(EDGE_HOSTS[0])["ACCESS_CLASSES"]
        )

    def test_class_remove_refuses_to_empty_a_default_class(self) -> None:
        before = self.inventory.snapshot()
        code, _, _ = self.inventory.run("class", "public", "--remove", "any")
        self.assertEqual(code, 1)
        self.assertEqual(self.inventory.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
