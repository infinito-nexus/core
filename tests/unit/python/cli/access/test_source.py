from __future__ import annotations

import unittest

from ._inventory import EDGE_HOSTS, OTHER_HOST, AccessInventory


class TestSourceVerbs(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = AccessInventory()
        self.addCleanup(self.inventory.close)

    def test_source_add_writes_the_source_into_every_edge_host(self) -> None:
        code, _, _ = self.inventory.run(
            "source", "add", "office-vpn", "10.200.0.0/24", "10.201.0.0/24"
        )
        self.assertEqual(code, 0)
        for host in EDGE_HOSTS:
            with self.subTest(host=host):
                document = self.inventory.document(host)
                self.assertEqual(
                    document["ACCESS_SOURCES"],
                    {"office-vpn": ["10.200.0.0/24", "10.201.0.0/24"]},
                )
                self.assertNotIn("ACCESS_CLASSES", document)
                self.assertIn(
                    "# hand-written comment that must survive",
                    self.inventory.text(host),
                )
                self.assertIn("!vault |", self.inventory.text(host))
        self.assertNotIn("ACCESS_SOURCES", self.inventory.document(OTHER_HOST))

    def test_source_add_refuses_a_built_in_name(self) -> None:
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("source", "add", "lan", "10.200.0.0/24")
        self.assertEqual(code, 1)
        self.assertIn("built-in", err)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_source_add_refuses_a_yaml_bool_word(self) -> None:
        before = self.inventory.snapshot()
        for word in ("on", "off", "yes", "no", "true", "false"):
            with self.subTest(word=word):
                code, out, err = self.inventory.run(
                    "source", "add", word, "10.9.0.0/16"
                )
                self.assertEqual((code, out), (1, ""))
                self.assertIn("YAML 1.1 bool word", err)
                self.assertEqual(self.inventory.snapshot(), before)

    def test_source_add_takes_y_and_n_as_plain_names(self) -> None:
        for word in ("y", "n"):
            with self.subTest(word=word):
                code, _, _ = self.inventory.run("source", "add", word, "10.9.0.0/16")
                self.assertEqual(code, 0)
        self.assertEqual(
            set(self.inventory.document(EDGE_HOSTS[0])["ACCESS_SOURCES"]), {"y", "n"}
        )

    def test_source_add_refuses_a_cidr_with_host_bits(self) -> None:
        before = self.inventory.snapshot()
        code, _, _ = self.inventory.run("source", "add", "office", "10.200.0.1/24")
        self.assertEqual(code, 1)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_source_remove_drops_an_unused_source(self) -> None:
        self.inventory.run("source", "add", "office", "10.200.0.0/24")
        code, _, _ = self.inventory.run("source", "remove", "office")
        self.assertEqual(code, 0)
        for host in EDGE_HOSTS:
            self.assertNotIn("ACCESS_SOURCES", self.inventory.document(host))

    def test_source_remove_refuses_a_source_a_class_names(self) -> None:
        self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.inventory.run("class", "administrator", "--add", "office")
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("source", "remove", "office")
        self.assertEqual(code, 1)
        self.assertIn("administrator", err)
        self.assertEqual(self.inventory.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
