from __future__ import annotations

import ipaddress
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = Path(PROJECT_ROOT) / "roles" / "svc-net-wireguard"
NETWORKS = Path(PROJECT_ROOT) / "group_vars" / "all" / "08_networks.yml"


class TestThePmtuFallbackTargets(unittest.TestCase):
    def _assert_public(self, addresses: list, version: int) -> None:
        self.assertTrue(addresses)
        for address in addresses:
            parsed = ipaddress.ip_address(address)
            self.assertEqual(version, parsed.version, address)
            self.assertTrue(parsed.is_global, address)

    def test_the_ipv6_resolvers_are_public_ipv6_addresses(self):
        services = load_yaml(ROLE / ROLE_FILE_META_SERVICES)
        self._assert_public(services["wireguard"]["pmtu_resolvers_ipv6"], 6)

    def test_the_ipv4_resolvers_are_public_ipv4_addresses(self):
        self._assert_public(load_yaml(NETWORKS)["NETWORK_PUBLIC_DNS_RESOLVERS"], 4)
