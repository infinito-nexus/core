# covers: utils/preflight/plan.py
import unittest

from utils.preflight.plan import address_plan_errors, plan_disagreements

ULA = "fd3c:9a51:7e02::/48"
AGREED = {"NETWORK_ROLE_INDEX_POOL": "10.192.0.0/12", "NETWORK_ULA_PREFIX": ULA}


def _errors(**changes):
    plan = {
        "role_pool": "10.192.0.0/12",
        "docker_pools": [{"base": "10.208.0.0/12", "size": 24}],
        "tor_virtual": "10.240.0.0/12",
        "mesh_pool": "10.100.0.0/16",
        "nested_docker_pools": [{"base": "192.168.68.0/22", "size": 24}],
        "nested_docker_bip": "192.168.67.1/24",
        "ula_prefix": ULA,
    }
    plan.update(changes)
    return address_plan_errors(**plan)


class TestAddressPlanErrors(unittest.TestCase):
    def test_the_platform_plan_is_disjoint(self):
        self.assertEqual(_errors(), [])

    def test_legacy_without_a_ula_checks_ipv4_only(self):
        self.assertEqual(_errors(ula_prefix=""), [])

    def test_the_role_pool_against_the_docker_pool(self):
        self.assertEqual(
            _errors(role_pool="10.208.0.0/12"),
            [
                (
                    "NETWORK_ROLE_INDEX_POOL (10.208.0.0/12) overlaps "
                    "NETWORK_DOCKER_ADDRESS_POOLS (10.208.0.0/12)"
                )
            ],
        )

    def test_the_tor_mesh_and_nested_docker_ranges_take_part(self):
        for change, owner in (
            ({"tor_virtual": "10.192.0.0/16"}, "NETWORK_TOR_VIRTUAL_CIDR"),
            ({"mesh_pool": "10.193.0.0/16"}, "NETWORK_MESH_POOL"),
            (
                {"nested_docker_pools": [{"base": "10.200.0.0/16", "size": 24}]},
                "NETWORK_NESTED_DOCKER_ADDRESS_POOLS",
            ),
            ({"nested_docker_bip": "10.194.0.1/24"}, "NETWORK_NESTED_DOCKER_BIP"),
        ):
            with self.subTest(owner=owner):
                errors = _errors(**change)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn(owner, errors[0])
                self.assertIn("NETWORK_ROLE_INDEX_POOL", errors[0])

    def test_the_nested_docker_bip_against_its_pool(self):
        errors = _errors(nested_docker_bip="192.168.69.1/24")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("NETWORK_NESTED_DOCKER_BIP", errors[0])

    def test_an_unusable_ula_is_reported(self):
        self.assertEqual(len(_errors(ula_prefix="fd00::/48")), 1)
        self.assertIn("random global ID", _errors(ula_prefix="fd00::/48")[0])

    def test_a_pool_without_a_base_is_reported(self):
        self.assertIn("without a base", _errors(docker_pools=[{"size": 24}])[0])

    def test_a_malformed_range_is_reported(self):
        self.assertEqual(len(_errors(mesh_pool="10.100.0.0/33")), 1)


class TestPlanDisagreements(unittest.TestCase):
    def test_hosts_that_agree_pass(self):
        self.assertEqual(plan_disagreements({"manager": AGREED, "worker": AGREED}), [])

    def test_a_moved_pool_names_the_hosts_behind_each_value(self):
        self.assertEqual(
            plan_disagreements(
                {
                    "manager": AGREED,
                    "worker-1": AGREED,
                    "worker-2": {**AGREED, "NETWORK_ROLE_INDEX_POOL": "10.64.0.0/12"},
                }
            ),
            [
                (
                    "NETWORK_ROLE_INDEX_POOL differs between the hosts of the swarm: "
                    "manager, worker-1 set '10.192.0.0/12'; worker-2 set '10.64.0.0/12'"
                )
            ],
        )

    def test_every_variable_that_differs_is_reported(self):
        errors = plan_disagreements(
            {
                "manager": AGREED,
                "worker": {
                    "NETWORK_ROLE_INDEX_POOL": "10.64.0.0/12",
                    "NETWORK_ULA_PREFIX": "fd11:2233:4455::/48",
                },
            }
        )
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(errors[0].startswith("NETWORK_ROLE_INDEX_POOL "))
        self.assertTrue(errors[1].startswith("NETWORK_ULA_PREFIX "))


if __name__ == "__main__":
    unittest.main()
