"""Every worktree slot must pin a valid swarm lab subnet of its own.

`scripts/system/worktree/up.sh` derives `INFINITO_SWARM_LAB_SUBNET` from the
slot. A derivation that overflows an octet yields an address Docker rejects at
network creation, and one that lands in a reserved range breaks the swarm at
runtime: inside NETWORK_TOR_VIRTUAL_CIDR svc-net-tor redirects every TCP
connection to Tor's TransPort, so the nodes cannot reach each other.
"""

from __future__ import annotations

import ipaddress
import re
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.env.parser import parse_static_env

from . import PROJECT_ROOT

_UP_SH = PROJECT_ROOT / "scripts/system/worktree/up.sh"
_LIB_SH = PROJECT_ROOT / "scripts/system/worktree/lib.sh"
_NETWORKS = PROJECT_ROOT / "group_vars/all/08_networks.yml"
_MAX_SLOT_RE = re.compile(r"^WORKTREE_MAX_SLOT=(?P<value>\d+)$", re.MULTILINE)
_LAB_PREFIX_RE = re.compile(r'^lab_prefix="(?P<template>[^"]+)"$', re.MULTILINE)
_LAB_SUBNET_RE = re.compile(
    r"^INFINITO_SWARM_LAB_SUBNET=\$\{lab_prefix\}\.0/24$", re.MULTILINE
)
_STACK6_PREFIX_RE = re.compile(r'^ula6_prefix="(?P<template>[^"]+)"$', re.MULTILINE)
_LAB6_PREFIX_RE = re.compile(r'^lab6_prefix="(?P<template>[^"]+)"$', re.MULTILINE)
_LAB_SUBNET6_RE = re.compile(
    r"^INFINITO_SWARM_LAB_SUBNET6=\$\{lab6_prefix\}::/64$", re.MULTILINE
)


def _reserved_networks() -> dict[str, ipaddress.IPv4Network]:
    networks = load_yaml_any(str(_NETWORKS), default_if_missing={})
    reserved = {
        "NETWORK_TOR_VIRTUAL_CIDR": networks["NETWORK_TOR_VIRTUAL_CIDR"],
        "NETWORK_MESH_POOL": networks["NETWORK_MESH_POOL"],
    }
    for index, pool in enumerate(networks["NETWORK_DOCKER_ADDRESS_POOLS"]):
        reserved[f"NETWORK_DOCKER_ADDRESS_POOLS[{index}]"] = pool["base"]
    for index, pool in enumerate(networks["NETWORK_NESTED_DOCKER_ADDRESS_POOLS"]):
        reserved[f"NETWORK_NESTED_DOCKER_ADDRESS_POOLS[{index}]"] = pool["base"]
    reserved["NETWORK_NESTED_DOCKER_BIP"] = networks["NETWORK_NESTED_DOCKER_BIP"]
    reserved["primary INFINITO_SWARM_LAB_SUBNET"] = parse_static_env(
        PROJECT_ROOT / "default.env"
    )["INFINITO_SWARM_LAB_SUBNET"]
    reserved["worktree INFINITO_SUBNET range"] = "172.30.0.0/16"
    return {
        name: ipaddress.ip_network(value, strict=False)
        for name, value in reserved.items()
    }


class TestWorktreeSwarmLabSubnet(unittest.TestCase):
    def setUp(self) -> None:
        source = read_text(str(_UP_SH))
        max_slot = _MAX_SLOT_RE.search(read_text(str(_LIB_SH)))
        lab_prefix = _LAB_PREFIX_RE.search(source)
        self.assertIsNotNone(max_slot, f"{_LIB_SH} declares no WORKTREE_MAX_SLOT")
        self.assertIsNotNone(lab_prefix, f"{_UP_SH} declares no lab_prefix")
        self.assertRegex(source, _LAB_SUBNET_RE)
        self.max_slot = int(max_slot.group("value"))
        self.template = lab_prefix.group("template")
        self.reserved = _reserved_networks()

    def _subnet(self, slot: int) -> ipaddress.IPv4Network:
        prefix = self.template.replace("${slot}", str(slot))
        return ipaddress.ip_network(f"{prefix}.0/24")

    def test_every_slot_pins_a_valid_distinct_unreserved_lab_subnet(self) -> None:
        seen: dict[ipaddress.IPv4Network, int] = {}
        for slot in range(1, self.max_slot + 1):
            with self.subTest(slot=slot):
                subnet = self._subnet(slot)
                clashes = sorted(
                    name
                    for name, network in self.reserved.items()
                    if subnet.overlaps(network)
                )
                self.assertEqual(
                    clashes, [], f"slot {slot} lab {subnet} overlaps {clashes}"
                )
                self.assertNotIn(
                    subnet, seen, f"slot {slot} repeats slot {seen.get(subnet)}"
                )
                seen[subnet] = slot


class TestWorktreeSwarmLabSubnet6(unittest.TestCase):
    def setUp(self) -> None:
        source = read_text(str(_UP_SH))
        max_slot = _MAX_SLOT_RE.search(read_text(str(_LIB_SH)))
        stack6 = _STACK6_PREFIX_RE.search(source)
        lab6 = _LAB6_PREFIX_RE.search(source)
        self.assertIsNotNone(max_slot, f"{_LIB_SH} declares no WORKTREE_MAX_SLOT")
        self.assertIsNotNone(stack6, f"{_UP_SH} declares no ula6_prefix")
        self.assertIsNotNone(lab6, f"{_UP_SH} declares no lab6_prefix")
        self.assertRegex(source, _LAB_SUBNET6_RE)
        slots = range(1, int(max_slot.group("value")) + 1)
        self.stacks = {
            self._subnet(stack6.group("template"), slot): slot for slot in slots
        }
        self.labs = [
            (slot, self._subnet(lab6.group("template"), slot)) for slot in slots
        ]
        static = parse_static_env(PROJECT_ROOT / "default.env")
        self.primary = {
            "primary INFINITO_SUBNET6": ipaddress.ip_network(
                static["INFINITO_SUBNET6"]
            ),
            "primary INFINITO_SWARM_LAB_SUBNET6": ipaddress.ip_network(
                static["INFINITO_SWARM_LAB_SUBNET6"]
            ),
        }

    @staticmethod
    def _subnet(template: str, slot: int) -> ipaddress.IPv6Network:
        return ipaddress.ip_network(f"{template.replace('${slot}', str(slot))}::/64")

    def test_every_slot_pins_a_distinct_lab_64_apart_from_every_stack_64(self) -> None:
        seen: dict[ipaddress.IPv6Network, int] = {}
        for slot, subnet in self.labs:
            with self.subTest(slot=slot):
                self.assertNotIn(
                    subnet,
                    self.stacks,
                    f"slot {slot} lab {subnet} is the stack /64 of slot "
                    f"{self.stacks.get(subnet)}",
                )
                clashes = sorted(
                    name
                    for name, network in self.primary.items()
                    if subnet.overlaps(network)
                )
                self.assertEqual(
                    clashes, [], f"slot {slot} lab {subnet} overlaps {clashes}"
                )
                self.assertNotIn(
                    subnet, seen, f"slot {slot} repeats slot {seen.get(subnet)}"
                )
                seen[subnet] = slot

    def test_the_primary_lab_64_is_no_stack_64(self) -> None:
        lab = self.primary["primary INFINITO_SWARM_LAB_SUBNET6"]
        self.assertNotIn(lab, self.stacks)
        self.assertFalse(lab.overlaps(self.primary["primary INFINITO_SUBNET6"]))


if __name__ == "__main__":
    unittest.main()
