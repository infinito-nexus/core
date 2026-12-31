# covers: utils/networks/address.py
"""Contract of the subnet address helpers.

The regex is consumed by JGroups' `match-address`, which applies it to the
addresses of local interfaces with implicit anchoring, so the tests match with
`fullmatch` over valid dotted quads only.
"""

from __future__ import annotations

import ipaddress
import re
import unittest
from typing import ClassVar

from utils.networks.address import (
    cidr_ranges,
    container_range,
    subnet_address_regex,
    subnet_gateway,
    subnet_host,
    turn_peers,
)

UNIVERSE = ipaddress.ip_network("192.168.0.0/16")


class TestSubnetAddressRegexShape(unittest.TestCase):
    def test_slash_24_pins_three_octets(self) -> None:
        self.assertEqual(subnet_address_regex("192.168.24.0/24"), r"192\.168\.24\.\d+")

    def test_slash_16_pins_two_octets(self) -> None:
        self.assertEqual(subnet_address_regex("192.168.0.0/16"), r"192\.168\.\d+\.\d+")

    def test_slash_8_pins_one_octet(self) -> None:
        self.assertEqual(subnet_address_regex("10.0.0.0/8"), r"10\.\d+\.\d+\.\d+")

    def test_slash_23_enumerates_the_two_third_octets(self) -> None:
        self.assertEqual(
            subnet_address_regex("192.168.24.0/23"), r"192\.168\.(24|25)\.\d+"
        )

    def test_slash_30_enumerates_the_four_host_octets(self) -> None:
        self.assertEqual(
            subnet_address_regex("192.168.24.0/30"), r"192\.168\.24\.(0|1|2|3)"
        )

    def test_slash_32_is_a_single_literal_address(self) -> None:
        self.assertEqual(subnet_address_regex("192.168.24.13/32"), r"192\.168\.24\.13")

    def test_the_dots_are_escaped(self) -> None:
        pattern = re.compile(subnet_address_regex("192.168.24.0/24"))
        self.assertIsNone(pattern.fullmatch("192a168a24a13"))


class TestSubnetAddressRegexExactness(unittest.TestCase):
    """Exhaustive: over every address of a /16, matching must equal membership."""

    SUBNETS = (
        "192.168.24.0/24",
        "192.168.24.0/23",
        "192.168.16.0/20",
        "192.168.0.0/17",
        "192.168.24.128/25",
        "192.168.24.0/30",
        "192.168.24.13/32",
        "192.168.0.0/16",
    )

    def test_regex_membership_equals_network_membership(self) -> None:
        addresses = [(str(a), int(a)) for a in UNIVERSE]
        for subnet in self.SUBNETS:
            with self.subTest(subnet=subnet):
                network = ipaddress.ip_network(subnet)
                low, high = int(network.network_address), int(network.broadcast_address)
                pattern = re.compile(subnet_address_regex(subnet))
                mismatches = [
                    text
                    for text, value in addresses
                    if bool(pattern.fullmatch(text)) != (low <= value <= high)
                ]
                self.assertEqual(mismatches[:5], [], f"{len(mismatches)} mismatches")

    def test_it_rejects_addresses_outside_the_universe(self) -> None:
        pattern = re.compile(subnet_address_regex("192.168.24.0/24"))
        for outside in ("172.18.0.18", "192.168.200.15", "10.0.0.1", "192.169.24.13"):
            with self.subTest(address=outside):
                self.assertIsNone(pattern.fullmatch(outside))


class TestSubnetAddressRegexEveryPrefix(unittest.TestCase):
    def test_boundaries_hold_for_every_prefix_length(self) -> None:
        for prefix in range(8, 33):
            network = ipaddress.ip_network(f"10.20.30.40/{prefix}", strict=False)
            with self.subTest(prefix=prefix, network=str(network)):
                pattern = re.compile(subnet_address_regex(str(network)))
                self.assertIsNotNone(pattern.fullmatch(str(network.network_address)))
                self.assertIsNotNone(pattern.fullmatch(str(network.broadcast_address)))
                below = int(network.network_address) - 1
                above = int(network.broadcast_address) + 1
                if below >= 0:
                    self.assertIsNone(
                        pattern.fullmatch(str(ipaddress.ip_address(below)))
                    )
                if above < 2**32:
                    self.assertIsNone(
                        pattern.fullmatch(str(ipaddress.ip_address(above)))
                    )


class TestSubnetAddressRegexRejects(unittest.TestCase):
    def test_host_bits_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            subnet_address_regex("192.168.24.13/24")

    def test_malformed_notation_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            subnet_address_regex("not-a-subnet")

    def test_an_empty_value_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            subnet_address_regex("")


class TestSubnetGateway(unittest.TestCase):
    def test_slash_24(self) -> None:
        self.assertEqual(subnet_gateway("192.168.24.0/24"), "192.168.24.1")

    def test_slash_16(self) -> None:
        self.assertEqual(subnet_gateway("192.168.0.0/16"), "192.168.0.1")

    def test_slash_8(self) -> None:
        self.assertEqual(subnet_gateway("10.0.0.0/8"), "10.0.0.1")

    def test_an_unaligned_subnet_gets_its_own_gateway(self) -> None:
        self.assertEqual(subnet_gateway("192.168.24.128/25"), "192.168.24.129")

    def test_it_is_the_first_usable_address_for_every_prefix(self) -> None:
        for prefix in range(8, 32):
            network = ipaddress.ip_network(f"10.20.30.40/{prefix}", strict=False)
            with self.subTest(prefix=prefix):
                self.assertEqual(subnet_gateway(str(network)), str(network[1]))

    def test_host_bits_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            subnet_gateway("192.168.24.13/24")

    def test_malformed_notation_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            subnet_gateway("not-a-subnet")

    def test_a_single_address_network_holds_no_gateway(self) -> None:
        with self.assertRaises(ValueError) as caught:
            subnet_gateway("10.0.0.1/32")
        self.assertIn("/32", str(caught.exception))


class TestSubnetHost(unittest.TestCase):
    def test_it_counts_from_the_network_address(self) -> None:
        self.assertEqual(subnet_host("192.168.24.128/25", 2), "192.168.24.130")

    def test_network_gateway_and_broadcast_are_no_host(self) -> None:
        for host in (0, 1, 255, 256, -1):
            with self.subTest(host=host), self.assertRaises(ValueError):
                subnet_host("192.168.24.0/24", host)

    def test_only_an_integer_is_a_host(self) -> None:
        for host in ("2", True, None):
            with self.subTest(host=host), self.assertRaises(TypeError):
                subnet_host("192.168.24.0/24", host)


class TestContainerRange(unittest.TestCase):
    def test_it_holds_every_address_but_the_hosts_own(self) -> None:
        for subnet in ("192.168.24.0/24", "192.168.105.240/28", "10.0.0.0/30"):
            with self.subTest(subnet=subnet):
                first, last = map(
                    ipaddress.ip_address, container_range(subnet).split("-")
                )
                outside = [
                    str(address)
                    for address in ipaddress.ip_network(subnet).hosts()
                    if not first <= address <= last
                ]
                self.assertEqual(outside, [subnet_gateway(subnet)])
                self.assertLess(last, ipaddress.ip_network(subnet).broadcast_address)

    def test_a_network_without_room_for_a_container_is_refused(self) -> None:
        for subnet in ("192.168.24.0/31", "192.168.24.0/32", "fd00::/64", ""):
            with self.subTest(subnet=subnet), self.assertRaises(ValueError):
                container_range(subnet)


class TestCidrRanges(unittest.TestCase):
    def test_ipv4(self) -> None:
        cases = {
            "0.0.0.0/8": "0.0.0.0-0.255.255.255",
            "10.0.0.0/8": "10.0.0.0-10.255.255.255",
            "100.64.0.0/10": "100.64.0.0-100.127.255.255",
            "169.254.0.0/16": "169.254.0.0-169.254.255.255",
            "172.16.0.0/12": "172.16.0.0-172.31.255.255",
        }
        self.assertEqual(cidr_ranges(list(cases)), list(cases.values()))

    def test_ipv6(self) -> None:
        cases = {
            "::1/128": "::1-::1",
            "::ffff:0:0/96": "::ffff:0.0.0.0-::ffff:255.255.255.255",
            "64:ff9b::/96": "64:ff9b::-64:ff9b::ffff:ffff",
            "fc00::/7": "fc00::-fdff:ffff:ffff:ffff:ffff:ffff:ffff:ffff",
            "fe80::/10": "fe80::-febf:ffff:ffff:ffff:ffff:ffff:ffff:ffff",
        }
        for cidr, expected in cases.items():
            with self.subTest(cidr=cidr):
                [found] = cidr_ranges([cidr])
                self.assertEqual(
                    [ipaddress.ip_address(a) for a in found.split("-")],
                    [ipaddress.ip_address(a) for a in expected.split("-")],
                )

    def test_empty_list(self) -> None:
        self.assertEqual(cidr_ranges([]), [])

    def test_host_bits_set_raises(self) -> None:
        with self.assertRaises(ValueError):
            cidr_ranges(["10.0.0.1/8"])

    def test_a_range_coturn_reads_as_unbounded_raises(self) -> None:
        for cidr in ("::/128", "::/96", "0.0.0.0/32"):
            with self.subTest(cidr=cidr), self.assertRaises(ValueError):
                cidr_ranges([cidr])


def _role(host: object, subnet: str) -> dict:
    return {"networks": {"local": {"subnet": subnet, "turn_peer_host": host}}}


class TestTurnPeers(unittest.TestCase):
    APPLICATIONS: ClassVar[dict] = {
        "media-b": _role(250, "192.168.42.0/24"),
        "media-a": _role(7, "192.168.41.0/24"),
        "relay": {"networks": {"local": {"subnet": "192.168.68.0/24"}}},
        "plain": {"services": {}},
    }

    def test_every_deployed_role_that_declares_one_is_named(self) -> None:
        self.assertEqual(
            turn_peers(self.APPLICATIONS, ["media-b", "relay", "media-a", "plain"]),
            ["192.168.41.7", "192.168.42.250"],
        )

    def test_a_role_of_another_host_is_left_out(self) -> None:
        self.assertEqual(
            turn_peers(self.APPLICATIONS, ["all", "media-a"]), ["192.168.41.7"]
        )

    def test_the_address_of_the_host_itself_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            turn_peers({"media": _role(1, "192.168.41.0/24")}, ["media"])


class TestBothAgreeOnEveryRoleSubnet(unittest.TestCase):
    def test_the_gateway_is_matched_by_the_regex(self) -> None:
        for subnet in TestSubnetAddressRegexExactness.SUBNETS:
            if ipaddress.ip_network(subnet).num_addresses < 2:
                continue
            with self.subTest(subnet=subnet):
                pattern = re.compile(subnet_address_regex(subnet))
                self.assertIsNotNone(pattern.fullmatch(subnet_gateway(subnet)))


if __name__ == "__main__":
    unittest.main()
