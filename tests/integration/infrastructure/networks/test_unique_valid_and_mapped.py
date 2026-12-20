"""Role networks declared under ``meta/networks.yml`` ``local`` and
``overlay.stream_relay`` MUST be valid, unique and non-overlapping across the
role tree, in both families: a literal ``subnet`` as well as the IPv4 slot and
the IPv6 /64 an ``index`` selects."""

from __future__ import annotations

import ipaddress
import unittest

from utils.meta.scan import iter_owned_networks, iter_subnets
from utils.networks import STREAM_RELAY
from utils.networks.plan import (
    IPV4_SLOT_PREFIX,
    next_free_index,
    overlaps,
    role_index_pool,
    role_ipv4_network,
    role_ipv6_network,
    slot_count,
)

SAMPLE_ULA = "fd3c:9a51:7e02::/48"
LITERAL_FIX = (
    "Fix: declare the suggested index instead of a literal subnet in the "
    "role's meta/networks.yml."
)


class TestNetworksUniqueValidAndMapped(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = role_index_pool()
        cls.slots = slot_count(cls.pool)
        cls.literals: dict[str, ipaddress.IPv4Network | ipaddress.IPv6Network] = {}
        cls.indexes: dict[str, int] = {}
        cls.prefixes: dict[str, int] = {}
        for owner, mapping in iter_owned_networks():
            subnet = mapping.get("subnet")
            if isinstance(subnet, str):
                try:
                    cls.literals[owner] = ipaddress.ip_network(subnet.strip())
                except ValueError as exc:
                    raise AssertionError(
                        f"Invalid subnet for '{owner}': {subnet!r} ({exc})"
                    ) from exc
            if "index" in mapping:
                cls.indexes[owner] = mapping["index"]
                cls.prefixes[owner] = mapping.get("prefixlen", IPV4_SLOT_PREFIX)

    def _suggestion(self) -> str:
        return (
            f"Next free index: {next_free_index(self.indexes.values(), self.slots)}. "
            + LITERAL_FIX
        )

    def test_every_index_is_valid(self):
        for owner, index in self.indexes.items():
            with self.subTest(owner=owner):
                try:
                    role_ipv4_network(self.pool, index, self.prefixes[owner])
                    role_ipv6_network(SAMPLE_ULA, index)
                except (TypeError, ValueError) as exc:
                    self.fail(f"{owner}: index {index!r}: {exc}")

    def test_a_stream_relay_network_is_checked_and_allocated_like_a_role_network(
        self,
    ):
        owner = f"svc-db-openldap:{STREAM_RELAY}"
        self.assertIn(owner, self.indexes)
        self.assertEqual(
            str(dict(iter_subnets())[owner]),
            role_ipv4_network(self.pool, self.indexes[owner], self.prefixes[owner]),
        )

    def test_unique_indexes(self):
        seen: dict[int, str] = {}
        dupes = []
        for owner, index in self.indexes.items():
            if index in seen:
                dupes.append(f"{seen[index]} and {owner} both use index {index}")
            else:
                seen[index] = owner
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
        for owner, net in self.literals.items():
            if net in seen:
                dupes.append(f"{seen[net]} and {owner} both use {net}")
            else:
                seen[net] = owner
        if dupes:
            self.fail(
                "Duplicate subnets detected:\n"
                + "\n".join(dupes)
                + "\n\n"
                + self._suggestion()
            )

    def test_no_overlapping_networks_in_either_family(self):
        ranges = [(f"'{owner}'", str(net)) for owner, net in self.literals.items()]
        for owner, index in self.indexes.items():
            ranges.append(
                (
                    f"'{owner}' index {index}",
                    role_ipv4_network(self.pool, index, self.prefixes[owner]),
                )
            )
            ranges.append(
                (f"'{owner}' index {index}", role_ipv6_network(SAMPLE_ULA, index))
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
