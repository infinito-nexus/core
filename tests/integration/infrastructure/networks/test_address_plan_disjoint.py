"""The ranges ``group_vars/all/08_networks.yml`` ships MUST stay disjoint in
both families, with any ULA /48 the inventory CLI may generate."""

from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any
from utils.networks.ula import generate_ula_prefix
from utils.preflight.plan import address_plan_errors


class TestAddressPlanDisjoint(unittest.TestCase):
    def test_the_shipped_plan_is_disjoint(self):
        from . import PROJECT_ROOT

        shipped = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))
        for ula in ("", generate_ula_prefix(), generate_ula_prefix()):
            with self.subTest(ula=ula):
                self.assertEqual(
                    address_plan_errors(
                        shipped["NETWORK_ROLE_INDEX_POOL"],
                        shipped["NETWORK_DOCKER_ADDRESS_POOLS"],
                        shipped["NETWORK_TOR_VIRTUAL_CIDR"],
                        shipped["NETWORK_MESH_POOL"],
                        shipped["NETWORK_NESTED_DOCKER_ADDRESS_POOLS"],
                        shipped["NETWORK_NESTED_DOCKER_BIP"],
                        ula,
                    ),
                    [],
                )


if __name__ == "__main__":
    unittest.main()
