"""Role networks declared under ``meta/networks.yml`` ``local`` MUST be valid,
unique and non-overlapping across the role tree, in both families: a literal
``subnet`` as well as the IPv4 slot and the IPv6 /64 an ``index`` selects."""

from __future__ import annotations

import ipaddress
import unittest

from utils.cache.yaml import load_yaml_any
from utils.networks.plan import (
    IPV4_SLOT_PREFIX,
    next_free_index,
    overlaps,
    role_ipv4_network,
    role_ipv6_network,
    slot_count,
)
from utils.roles.mapping import ROLE_FILE_META_NETWORKS

SAMPLE_ULA = "fd3c:9a51:7e02::/48"
LITERAL_FIX = (
    "Fix: declare local.index with the suggested index instead of a literal "
    "subnet in the role's meta/networks.yml."
)


class TestNetworksUniqueValidAndMapped(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from . import PROJECT_ROOT

        shipped = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))
        cls.pool = shipped["NETWORK_ROLE_INDEX_POOL"]
        cls.slots = slot_count(cls.pool)
        cls.literals: dict[str, ipaddress.IPv4Network | ipaddress.IPv6Network] = {}
        cls.indexes: dict[str, int] = {}
        cls.prefixes: dict[str, int] = {}
        for networks_file in sorted(
            (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_NETWORKS}")
        ):
            role = networks_file.parent.parent.name
            local = (load_yaml_any(str(networks_file)) or {}).get("local")
            if not isinstance(local, dict):
                continue
            subnet = local.get("subnet")
            if isinstance(subnet, str):
                try:
                    cls.literals[role] = ipaddress.ip_network(subnet.strip())
                except ValueError as exc:
                    raise AssertionError(
                        f"Invalid subnet for role '{role}': {subnet!r} ({exc})"
                    ) from exc
            if "index" in local:
                cls.indexes[role] = local["index"]
                cls.prefixes[role] = local.get("prefixlen", IPV4_SLOT_PREFIX)

    def _suggestion(self) -> str:
        return (
            f"Next free index: {next_free_index(self.indexes.values(), self.slots)}. "
            + LITERAL_FIX
        )

    def test_every_index_is_valid(self):
        for role, index in self.indexes.items():
            with self.subTest(role=role):
                try:
                    role_ipv4_network(self.pool, index, self.prefixes[role])
                    role_ipv6_network(SAMPLE_ULA, index)
                except (TypeError, ValueError) as exc:
                    self.fail(f"{role}: local.index {index!r}: {exc}")

    def test_unique_indexes(self):
        seen: dict[int, str] = {}
        dupes = []
        for role, index in self.indexes.items():
            if index in seen:
                dupes.append(f"{seen[index]} and {role} both use index {index}")
            else:
                seen[index] = role
        if dupes:
            self.fail(
                "Duplicate indexes detected:\n"
                + "\n".join(dupes)
                + "\n\n"
                + self._suggestion()
            )

    def test_unique_subnets(self):
        seen: dict[ipaddress.IPv4Network | ipaddress.IPv6Network, str] = {}
        dupes = []
        for role, net in self.literals.items():
            if net in seen:
                dupes.append(f"{seen[net]} and {role} both use {net}")
            else:
                seen[net] = role
        if dupes:
            self.fail(
                "Duplicate subnets detected:\n"
                + "\n".join(dupes)
                + "\n\n"
                + self._suggestion()
            )

    def test_no_overlapping_networks_in_either_family(self):
        ranges = [(f"'{role}'", str(net)) for role, net in self.literals.items()]
        for role, index in self.indexes.items():
            ranges.append(
                (
                    f"'{role}' index {index}",
                    role_ipv4_network(self.pool, index, self.prefixes[role]),
                )
            )
            ranges.append(
                (f"'{role}' index {index}", role_ipv6_network(SAMPLE_ULA, index))
            )
        found = overlaps(ranges)
        if found:
            self.fail(
                "Network overlaps detected:\n"
                + "\n".join(found)
                + "\n\n"
                + self._suggestion()
            )


if __name__ == "__main__":
    unittest.main()
