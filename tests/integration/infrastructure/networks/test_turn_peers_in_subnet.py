"""A ``meta/networks.yml`` ``local.turn_peer_host`` MUST name a host of the
role's own IPv4 ``local.subnet`` other than its gateway: coturn allows exactly
that address through its denylist, and Docker refuses a pinned address outside
the network."""

from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any
from utils.networks.address import subnet_host
from utils.networks.plan import local_subnet, role_index_pool
from utils.roles.mapping import ROLE_FILE_META_NETWORKS


class TestTurnPeersInSubnet(unittest.TestCase):
    def test_every_turn_peer_is_a_host_of_its_subnet(self):
        from . import PROJECT_ROOT

        declared: dict[str, tuple[str, object]] = {}
        for networks_file in sorted(
            (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_NETWORKS}")
        ):
            local = (load_yaml_any(str(networks_file)) or {}).get("local")
            if isinstance(local, dict) and "turn_peer_host" in local:
                role = networks_file.parent.parent.name
                declared[role] = (
                    local_subnet(local, role_index_pool()),
                    local["turn_peer_host"],
                )

        self.assertIn("web-app-nextcloud", declared)
        for role, (subnet, host) in declared.items():
            with self.subTest(role=role):
                try:
                    subnet_host(subnet, host)
                except (TypeError, ValueError) as exc:
                    self.fail(f"{role}: turn_peer_host {host!r}: {exc}")

    def test_no_role_declares_a_literal_turn_peer(self):
        from . import PROJECT_ROOT

        literal = [
            networks_file.parent.parent.name
            for networks_file in sorted(
                (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_NETWORKS}")
            )
            if "turn_peer"
            in ((load_yaml_any(str(networks_file)) or {}).get("local") or {})
        ]
        self.assertEqual(
            literal,
            [],
            "declare turn_peer_host so the address follows the role's subnet",
        )


if __name__ == "__main__":
    unittest.main()
