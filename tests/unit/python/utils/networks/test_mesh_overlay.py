# covers: utils/networks/mesh_overlay.py
import json
import unittest

from utils.networks.mesh_overlay import (
    chain_name,
    forwarded,
    interface_addresses,
    mtu_probe,
    overlay_of,
    readdressed,
    tunnel_addresses,
)

IPV4 = {"name": "wg0", "address": "10.100.1.11", "subnet": "10.100.1.0/24"}
DUAL = {
    **IPV4,
    "overlay": "dual",
    "address6": "fd12:3456:789a:2101::b",
    "subnet6": "fd12:3456:789a:2101::/64",
}


def _live(*addresses: tuple[str, int, str]) -> str:
    return json.dumps(
        [
            {
                "ifname": "wg0",
                "addr_info": [
                    {"local": local, "prefixlen": prefixlen, "scope": scope}
                    for local, prefixlen, scope in addresses
                ],
            }
        ]
    )


class TestOverlayOf(unittest.TestCase):
    def test_a_silent_mesh_is_ipv4(self):
        self.assertEqual("", overlay_of({"name": "wg0"}))

    def test_an_empty_or_null_overlay_is_ipv4(self):
        self.assertEqual("", overlay_of({"name": "wg0", "overlay": ""}))
        self.assertEqual("", overlay_of({"name": "wg0", "overlay": None}))

    def test_ipv4_is_accepted_as_the_explicit_default(self):
        self.assertEqual("", overlay_of({"name": "wg0", "overlay": "ipv4"}))

    def test_dual_is_accepted(self):
        self.assertEqual("dual", overlay_of({"name": "wg0", "overlay": "dual"}))

    def test_any_other_value_is_refused_naming_the_mesh(self):
        for value in ("ipv6", "Dual", "both", True):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "wg0"):
                overlay_of({"name": "wg0", "overlay": value})


class TestInterfaceAddresses(unittest.TestCase):
    def test_an_ipv4_mesh_holds_its_ipv4_address(self):
        self.assertEqual(["10.100.1.11/24"], interface_addresses(IPV4))

    def test_a_dual_mesh_holds_both_addresses_ipv4_first(self):
        self.assertEqual(
            ["10.100.1.11/24", "fd12:3456:789a:2101::b/64"], interface_addresses(DUAL)
        )

    def test_an_ipv4_mesh_ignores_a_stray_ipv6_address(self):
        stray = {**IPV4, "address6": "fd12::b", "subnet6": "fd12::/64"}
        self.assertEqual(["10.100.1.11/24"], interface_addresses(stray))

    def test_a_dual_mesh_without_its_ipv6_address_is_refused(self):
        for missing in ("address6", "subnet6"):
            entry = {key: value for key, value in DUAL.items() if key != missing}
            with (
                self.subTest(missing=missing),
                self.assertRaisesRegex(ValueError, "cli.administration.inventory.mesh"),
            ):
                interface_addresses(entry)


class TestReaddressed(unittest.TestCase):
    def test_the_rendered_addresses_are_no_change(self):
        live = _live(
            ("10.100.1.11", 24, "global"), ("fd12:3456:789a:2101::b", 64, "global")
        )
        self.assertFalse(readdressed(live, DUAL))

    def test_a_link_local_address_is_left_out(self):
        live = _live(("10.100.1.11", 24, "global"), ("fe80::1", 64, "link"))
        self.assertFalse(readdressed(live, IPV4))

    def test_an_ipv4_mesh_turning_dual_is_a_change(self):
        self.assertTrue(readdressed(_live(("10.100.1.11", 24, "global")), DUAL))

    def test_a_dual_mesh_turning_ipv4_is_a_change(self):
        live = _live(
            ("10.100.1.11", 24, "global"), ("fd12:3456:789a:2101::b", 64, "global")
        )
        self.assertTrue(readdressed(live, IPV4))

    def test_a_moved_ipv4_address_is_a_change(self):
        self.assertTrue(readdressed(_live(("10.100.1.12", 24, "global")), IPV4))

    def test_an_interface_without_output_is_a_change(self):
        self.assertTrue(readdressed("", IPV4))


class TestTunnelAddresses(unittest.TestCase):
    def test_each_peer_contributes_ipv4_then_ipv6(self):
        peers = [
            {"address": "10.100.1.1", "address6": "fd12:3456:789a:2101::1"},
            {"address": "10.100.1.11"},
        ]
        self.assertEqual(
            ["10.100.1.1", "fd12:3456:789a:2101::1", "10.100.1.11"],
            tunnel_addresses(peers),
        )

    def test_no_peer_yields_nothing(self):
        self.assertEqual([], tunnel_addresses([]))


class TestMtuProbe(unittest.TestCase):
    def test_an_ipv4_peer_is_pinged_over_ipv4_minus_28(self):
        self.assertEqual(
            [
                "/bin/ping",
                "-4",
                "-c",
                "2",
                "-W",
                "2",
                "-M",
                "do",
                "-s",
                "1342",
                "10.100.1.1",
            ],
            mtu_probe("10.100.1.1", 1370, "/bin/ping", 28, 48),
        )

    def test_an_ipv6_peer_is_pinged_over_ipv6_minus_48(self):
        self.assertEqual(
            [
                "/bin/ping",
                "-6",
                "-c",
                "2",
                "-W",
                "2",
                "-M",
                "do",
                "-s",
                "1322",
                "fd12:3456:789a:2101::1",
            ],
            mtu_probe("fd12:3456:789a:2101::1", 1370, "/bin/ping", 28, 48),
        )

    def test_the_numbers_may_arrive_as_text(self):
        self.assertEqual(
            "1342", mtu_probe("10.100.1.1", "1370", "/bin/ping", "28", "48")[-2]
        )


FORWARDING_HUB = {
    "is_hub": True,
    "forwards": [
        {
            "sources": ["10.100.1.11/32", "fd12:3456:789a:2101::b/128"],
            "ranges": ["10.100.1.0/24", "fd12:3456:789a:2101::/64"],
        },
        {"sources": ["10.100.1.12/32"], "ranges": ["10.100.0.0/16"]},
    ],
}


class TestForwarded(unittest.TestCase):
    HUB = FORWARDING_HUB

    def test_each_family_keeps_its_own_sources_and_ranges(self):
        self.assertEqual(
            [
                {"sources": ["10.100.1.11/32"], "ranges": ["10.100.1.0/24"]},
                {"sources": ["10.100.1.12/32"], "ranges": ["10.100.0.0/16"]},
            ],
            forwarded(self.HUB, 4),
        )
        self.assertEqual(
            [
                {
                    "sources": ["fd12:3456:789a:2101::b/128"],
                    "ranges": ["fd12:3456:789a:2101::/64"],
                }
            ],
            forwarded(self.HUB, "6"),
        )

    def test_a_spoke_forwards_nothing_whatever_it_carries(self):
        self.assertEqual([], forwarded({**self.HUB, "is_hub": False}, 4))

    def test_a_hub_without_forwards_forwards_nothing(self):
        self.assertEqual([], forwarded({"is_hub": True}, 6))

    def test_any_other_family_is_refused(self):
        with self.assertRaisesRegex(ValueError, "family"):
            forwarded(self.HUB, 5)

    def test_a_range_with_host_bits_is_refused(self):
        broken = {
            "is_hub": True,
            "forwards": [{"sources": ["10.100.1.11/32"], "ranges": ["10.100.1.1/24"]}],
        }
        with self.assertRaises(ValueError):
            forwarded(broken, 4)


class TestChainName(unittest.TestCase):
    def test_a_plain_mesh_name_is_prefixed(self):
        self.assertEqual("mesh_wg0", chain_name("wg0"))

    def test_characters_nft_rejects_in_a_chain_name_are_replaced(self):
        self.assertEqual("mesh_wg_data_1", chain_name("wg-data.1"))
