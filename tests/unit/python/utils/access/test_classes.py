from __future__ import annotations

import unittest

from utils import PROJECT_ROOT
from utils.access.classes import (
    AccessError,
    admits,
    operator_sources,
    resolve,
    validate_classes,
)
from utils.access.sources import builtin_sources
from utils.cache.yaml import load_yaml_any

ACCESS = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/09_access.yml"))
NETWORKS = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))
SOURCES = builtin_sources(
    mesh_ranges=["10.100.0.0/16"],
    private_cidrs=NETWORKS["NETWORK_PRIVATE_CIDRS"],
    role_subnets=["192.168.101.0/28"],
    docker_address_pools=NETWORKS["NETWORK_DOCKER_ADDRESS_POOLS"],
    live_subnets=[],
)
OFFICE = operator_sources(
    {"office": "10.200.0.0/24", "outside": "203.0.113.0/24", "wide": "10.200.0.0/23"}
)
KNOWN = {**SOURCES, **OFFICE}


class TestDefaultClasses(unittest.TestCase):
    def test_the_default_classes_lock_nothing_admin(self) -> None:
        classes = resolve(validate_classes(ACCESS["ACCESS_CLASSES"], KNOWN), KNOWN)
        for source in ("outside", "tor", "docker", "mesh"):
            self.assertTrue(admits(classes["public"], source, KNOWN), source)
            self.assertTrue(admits(classes["administrator"], source, KNOWN), source)
        self.assertTrue(admits(classes["internal"], "mesh", KNOWN))
        self.assertTrue(admits(classes["internal"], "docker", KNOWN))
        self.assertFalse(admits(classes["internal"], "outside", KNOWN))
        self.assertFalse(admits(classes["internal"], "tor", KNOWN))
        self.assertEqual(operator_sources(ACCESS["ACCESS_SOURCES"]), {})


class TestOperatorSources(unittest.TestCase):
    def test_operator_sources_are_validated(self) -> None:
        self.assertEqual(
            operator_sources({"office-vpn": "10.200.0.0/24"}),
            {"office-vpn": ["10.200.0.0/24"]},
        )
        cases = {
            "ACCESS_SOURCES.lan": {"lan": "10.200.0.0/24"},
            "ACCESS_SOURCES.Office": {"Office": "10.200.0.0/24"},
            "ACCESS_SOURCES.office": {"office": ["10.200.0.1/24"]},
            "ACCESS_SOURCES.empty": {"empty": []},
        }
        for key, raw in cases.items():
            with self.subTest(key=key), self.assertRaisesRegex(AccessError, key):
                operator_sources(raw)


class TestClasses(unittest.TestCase):
    def test_classes_are_validated(self) -> None:
        valid = {"public": ["any"], "internal": ["mesh"], "administrator": ["lan"]}
        self.assertEqual(validate_classes(valid, SOURCES), valid)
        cases = {
            "ACCESS_CLASSES.administrator": {"public": ["any"], "internal": ["mesh"]},
            "ACCESS_CLASSES.internal": {**valid, "internal": ["office-vpn"]},
            "ACCESS_CLASSES.Ops": {**valid, "Ops": ["lan"]},
            "ACCESS_CLASSES.ops": {**valid, "ops": []},
        }
        for key, raw in cases.items():
            with self.subTest(key=key), self.assertRaisesRegex(AccessError, key):
                validate_classes(raw, SOURCES)

    def test_a_yaml_bool_word_is_no_source_or_class_name(self) -> None:
        valid = {"public": ["any"], "internal": ["mesh"], "administrator": ["lan"]}
        for word in ("on", "off", "yes", "no", "true", "false", True, False):
            with self.subTest(word=word):
                with self.assertRaisesRegex(AccessError, "YAML 1.1 bool word"):
                    operator_sources({word: "10.9.0.0/16"})
                with self.assertRaisesRegex(AccessError, "YAML 1.1 bool word"):
                    validate_classes({**valid, word: ["lan"]}, SOURCES)

    def test_y_and_n_stay_plain_names(self) -> None:
        valid = {"public": ["any"], "internal": ["mesh"], "administrator": ["lan"]}
        self.assertEqual(
            set(operator_sources({"y": "10.9.0.0/16", "n": "10.10.0.0/16"})),
            {"y", "n"},
        )
        self.assertIn("y", validate_classes({**valid, "y": ["lan"]}, SOURCES))

    def test_a_bool_member_is_named_as_a_bool_word(self) -> None:
        valid = {"public": ["any"], "internal": ["mesh"], "administrator": ["lan"]}
        with self.assertRaisesRegex(AccessError, "YAML 1.1 bool word"):
            validate_classes({**valid, "internal": ["mesh", True]}, SOURCES)

    def test_an_added_class_with_an_operator_source_resolves(self) -> None:
        raw = {**ACCESS["ACCESS_CLASSES"], "ops": ["office"]}
        classes = resolve(validate_classes(raw, KNOWN), KNOWN)
        self.assertTrue(admits(classes["ops"], "office", KNOWN))
        self.assertFalse(admits(classes["ops"], "wide", KNOWN))
        self.assertFalse(admits(classes["ops"], "tor", KNOWN))

    def test_only_tor_or_any_admit_the_onion_listener(self) -> None:
        raw = {**ACCESS["ACCESS_CLASSES"], "onion": ["tor"], "lan_only": ["lan"]}
        classes = resolve(validate_classes(raw, KNOWN), KNOWN)
        self.assertEqual(
            {name: geo.onion for name, geo in classes.items()},
            {
                "public": True,
                "internal": False,
                "administrator": True,
                "onion": True,
                "lan_only": False,
            },
        )
        self.assertEqual(classes["onion"].allowed, ())


if __name__ == "__main__":
    unittest.main()
