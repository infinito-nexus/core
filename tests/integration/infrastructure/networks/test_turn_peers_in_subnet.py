"""A ``meta/networks.yml.local.turn_peer`` MUST be a host address of the role's
own ``local.subnet``: coturn allows exactly that address through its denylist,
and Docker refuses a pinned address outside the network."""

from __future__ import annotations

import ipaddress
import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_NETWORKS


class TestTurnPeersInSubnet(unittest.TestCase):
    def test_every_turn_peer_is_a_host_of_its_subnet(self):
        from . import PROJECT_ROOT

        declared: dict[str, tuple[str, str]] = {}
        for networks_file in sorted(
            (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_NETWORKS}")
        ):
            local = (load_yaml_any(str(networks_file)) or {}).get("local")
            if isinstance(local, dict) and "turn_peer" in local:
                role = networks_file.parent.parent.name
                declared[role] = (str(local.get("subnet")), str(local["turn_peer"]))

        self.assertIn("web-app-nextcloud", declared)
        for role, (subnet, peer) in declared.items():
            with self.subTest(role=role):
                network = ipaddress.IPv4Network(subnet)
                address = ipaddress.IPv4Address(peer)
                self.assertIn(
                    address,
                    list(network.hosts())[1:],
                    f"{role}: turn_peer {peer} is no host address of {subnet} "
                    "other than the gateway",
                )


if __name__ == "__main__":
    unittest.main()
