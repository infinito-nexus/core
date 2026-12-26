# covers: group_vars/all/08_networks.yml
import ipaddress
import unittest
import unittest.mock as mock

from utils.networks.plan import (
    derive_local_networks,
    local_subnet,
    next_free_index,
    overlaps,
    play_role_index_pool,
    role_index_pool,
    role_ipv4_network,
    role_ipv6_network,
    slot_count,
    swarm_gwbridge_ipv6_network,
    ula_blocks,
)

POOL = "10.192.0.0/12"
ULA = "fd3c:9a51:7e02::/48"


class TestLocalSubnet(unittest.TestCase):
    def test_the_shipped_pool_is_the_index_pool(self):
        self.assertEqual(role_index_pool(), POOL)

    def test_an_index_takes_its_whole_slot(self):
        self.assertEqual(local_subnet({"index": 41}, POOL), "10.192.41.0/24")

    def test_a_prefixlen_takes_the_start_of_the_slot(self):
        self.assertEqual(
            local_subnet({"index": 105, "prefixlen": 28}, POOL), "10.192.105.0/28"
        )

    def test_a_literal_subnet_wins(self):
        self.assertEqual(
            local_subnet({"subnet": "10.7.7.0/24", "index": 83}, POOL), "10.7.7.0/24"
        )

    def test_neither_yields_empty(self):
        self.assertEqual(local_subnet({"turn_peer_host": 250}, POOL), "")

    def test_an_index_outside_the_pool_raises(self):
        with self.assertRaises(ValueError):
            local_subnet({"index": 4096}, POOL)


class TestDeriveLocalNetworks(unittest.TestCase):
    def test_an_index_gains_its_subnet_and_named_hosts(self):
        shared = {"local": {"index": 41, "dns_resolver_host": 250}}
        applications = {"web-app-x": {"networks": shared}}
        derive_local_networks(applications, POOL)
        self.assertEqual(
            applications["web-app-x"]["networks"]["local"],
            {
                "index": 41,
                "dns_resolver_host": 250,
                "subnet": "10.192.41.0/24",
                "dns_resolver": "10.192.41.250",
            },
        )
        self.assertEqual(shared, {"local": {"index": 41, "dns_resolver_host": 250}})

    def test_a_stream_relay_index_gains_its_subnet(self):
        relay = {"index": 112, "prefixlen": 28}
        applications = {"web-app-x": {"networks": {"overlay": {"stream_relay": relay}}}}
        derive_local_networks(applications, POOL)
        self.assertEqual(
            applications["web-app-x"]["networks"]["overlay"]["stream_relay"]["subnet"],
            "10.192.112.0/28",
        )

    def test_a_network_without_an_index_is_left_as_it_is(self):
        networks = {"local": {"subnet": "10.7.7.0/24"}}
        applications = {"web-app-x": {"networks": networks}, "web-app-y": {}}
        derive_local_networks(applications, POOL)
        self.assertIs(applications["web-app-x"]["networks"], networks)
        self.assertEqual(applications["web-app-y"], {})

    def test_a_host_outside_the_slot_names_the_role(self):
        applications = {
            "web-app-x": {"networks": {"local": {"index": 41, "a_host": 1}}}
        }
        with self.assertRaisesRegex(ValueError, "^web-app-x networks.local: "):
            derive_local_networks(applications, POOL)


class TestPlayRoleIndexPool(unittest.TestCase):
    REFERENCE = "{{ NETWORK_PRIVATE_CIDRS.role }}"

    def test_outside_a_play_the_shipped_pool_answers(self):
        self.assertEqual(play_role_index_pool({}, None), POOL)

    def test_a_literal_pool_is_taken_as_the_play_sets_it(self):
        self.assertEqual(
            play_role_index_pool({"NETWORK_ROLE_INDEX_POOL": " 10.64.0.0/12 "}, None),
            "10.64.0.0/12",
        )

    def test_a_reference_is_rendered_by_the_templar(self):
        templar = mock.MagicMock()
        templar.template.side_effect = lambda text: {self.REFERENCE: "10.64.0.0/12"}[
            str(text)
        ]
        self.assertEqual(
            play_role_index_pool({"NETWORK_ROLE_INDEX_POOL": self.REFERENCE}, templar),
            "10.64.0.0/12",
        )

    def test_a_reference_without_a_templar_fails_loudly(self):
        with self.assertRaises(ValueError):
            play_role_index_pool({"NETWORK_ROLE_INDEX_POOL": self.REFERENCE}, None)


class TestRoleIpv4Network(unittest.TestCase):
    def test_the_index_picks_its_24_slot(self):
        self.assertEqual(role_ipv4_network(POOL, 0, 24), "10.192.0.0/24")
        self.assertEqual(role_ipv4_network(POOL, 5, 24), "10.192.5.0/24")
        self.assertEqual(role_ipv4_network(POOL, 256, 24), "10.193.0.0/24")
        self.assertEqual(role_ipv4_network(POOL, 4095, 24), "10.207.255.0/24")

    def test_without_a_prefixlen_the_network_is_its_whole_slot(self):
        self.assertEqual(role_ipv4_network(POOL, 5, None), "10.192.5.0/24")

    def test_a_longer_prefix_stays_at_the_start_of_its_slot(self):
        self.assertEqual(role_ipv4_network(POOL, 7, 28), "10.192.7.0/28")
        network = ipaddress.ip_network(role_ipv4_network(POOL, 7, 28))
        self.assertTrue(network.subnet_of(ipaddress.ip_network("10.192.7.0/24")))

    def test_an_index_outside_the_pool_is_refused(self):
        for index in (-1, 4096):
            with self.subTest(index=index), self.assertRaises(ValueError):
                role_ipv4_network(POOL, index, 24)

    def test_a_prefix_wider_than_a_slot_or_too_narrow_is_refused(self):
        for prefixlen in (23, 31, 32):
            with self.subTest(prefixlen=prefixlen), self.assertRaises(ValueError):
                role_ipv4_network(POOL, 1, prefixlen)

    def test_non_integers_are_refused(self):
        for index in ("5", 5.0, True, None):
            with self.subTest(index=index), self.assertRaises(TypeError):
                role_ipv4_network(POOL, index, 24)
        with self.assertRaises(TypeError):
            role_ipv4_network(POOL, 5, "24")

    def test_the_pool_must_hold_whole_slots(self):
        self.assertEqual(slot_count(POOL), 4096)
        self.assertEqual(slot_count("10.192.0.0/24"), 1)
        for pool in ("10.192.0.0/25", "fd3c:9a51:7e02::/52", "10.192.0.1/12"):
            with self.subTest(pool=pool), self.assertRaises(ValueError):
                slot_count(pool)


class TestRoleIpv6Network(unittest.TestCase):
    def test_the_index_picks_its_64_in_the_role_52(self):
        self.assertEqual(role_ipv6_network(ULA, 0), "fd3c:9a51:7e02::/64")
        self.assertEqual(role_ipv6_network(ULA, 5), "fd3c:9a51:7e02:5::/64")
        self.assertEqual(role_ipv6_network(ULA, 4095), "fd3c:9a51:7e02:fff::/64")

    def test_every_slot_lies_in_the_role_block(self):
        block = ipaddress.ip_network(ula_blocks(ULA)["role"])
        for index in (0, 1, 2048, 4095):
            with self.subTest(index=index):
                self.assertTrue(
                    ipaddress.ip_network(role_ipv6_network(ULA, index)).subnet_of(block)
                )

    def test_an_index_outside_the_block_is_refused(self):
        for index in (-1, 4096):
            with self.subTest(index=index), self.assertRaises(ValueError):
                role_ipv6_network(ULA, index)

    def test_an_unusable_ula_is_refused(self):
        for prefix in ("", "fd00::/48", "fd3c:9a51::/32", "2001:db8:1::/48"):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                role_ipv6_network(prefix, 1)

    def test_the_families_are_independent(self):
        self.assertEqual(
            role_ipv6_network("fd11:2233:4455::/48", 5), "fd11:2233:4455:5::/64"
        )
        self.assertEqual(role_ipv4_network("10.208.0.0/12", 5, 24), "10.208.5.0/24")


class TestUlaBlocks(unittest.TestCase):
    def test_the_layout_of_decision_5(self):
        self.assertEqual(
            ula_blocks(ULA),
            {
                "role": "fd3c:9a51:7e02::/52",
                "docker": "fd3c:9a51:7e02:1000::/52",
                "swarm": "fd3c:9a51:7e02:2000::/56",
                "wireguard": "fd3c:9a51:7e02:2100::/56",
                "nested_docker": "fd3c:9a51:7e02:2200::/56",
            },
        )

    def test_the_blocks_are_disjoint_and_inside_the_48(self):
        blocks = ula_blocks(ULA)
        self.assertEqual(overlaps(blocks.items()), [])
        for network in blocks.values():
            with self.subTest(network=network):
                self.assertTrue(
                    ipaddress.ip_network(network).subnet_of(ipaddress.ip_network(ULA))
                )


class TestSwarmGwbridgeIpv6Network(unittest.TestCase):
    def test_the_first_64_of_the_swarm_block(self):
        self.assertEqual(swarm_gwbridge_ipv6_network(ULA), "fd3c:9a51:7e02:2000::/64")

    def test_it_lies_in_the_swarm_block(self):
        self.assertTrue(
            ipaddress.ip_network(swarm_gwbridge_ipv6_network(ULA)).subnet_of(
                ipaddress.ip_network(ula_blocks(ULA)["swarm"])
            )
        )

    def test_an_unusable_ula_is_refused(self):
        with self.assertRaises(ValueError):
            swarm_gwbridge_ipv6_network("fd00::/48")


class TestNextFreeIndex(unittest.TestCase):
    def test_the_lowest_gap_is_suggested(self):
        self.assertEqual(next_free_index([], 4096), 0)
        self.assertEqual(next_free_index([0, 1, 3], 4096), 2)
        self.assertEqual(next_free_index([1, 0, 2], 4096), 3)

    def test_a_full_plan_is_reported(self):
        with self.assertRaises(ValueError):
            next_free_index(range(4), 4)


class TestOverlaps(unittest.TestCase):
    def test_overlapping_ranges_of_one_family_are_reported(self):
        self.assertEqual(
            overlaps(
                [
                    ("roles", "10.192.0.0/12"),
                    ("docker", "10.200.0.0/16"),
                    ("ula roles", "fd3c:9a51:7e02::/52"),
                    ("ula slot", "fd3c:9a51:7e02:5::/64"),
                ]
            ),
            [
                "roles (10.192.0.0/12) overlaps docker (10.200.0.0/16)",
                "ula roles (fd3c:9a51:7e02::/52) overlaps ula slot (fd3c:9a51:7e02:5::/64)",
            ],
        )

    def test_disjoint_and_cross_family_ranges_pass(self):
        self.assertEqual(
            overlaps(
                [
                    ("roles", "10.192.0.0/12"),
                    ("docker", "10.208.0.0/12"),
                    ("tor", "10.240.0.0/12"),
                    ("ula", "fd3c:9a51:7e02::/48"),
                ]
            ),
            [],
        )

    def test_a_malformed_cidr_is_refused(self):
        with self.assertRaises(ValueError):
            overlaps([("roles", "10.192.0.0/33")])


if __name__ == "__main__":
    unittest.main()
