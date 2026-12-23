# covers: utils/networks/address.py
from __future__ import annotations

import unittest

from utils.networks.address import subnet_host


class TestSubnetHost(unittest.TestCase):
    def test_the_host_number_counts_from_the_network_address(self) -> None:
        self.assertEqual(subnet_host("192.168.41.0/24", 250), "192.168.41.250")
        self.assertEqual(subnet_host("10.192.5.0/24", 250), "10.192.5.250")

    def test_the_address_follows_a_moved_subnet(self) -> None:
        self.assertEqual(subnet_host("192.168.141.0/24", 250), "192.168.141.250")

    def test_the_first_and_last_service_hosts_are_accepted(self) -> None:
        self.assertEqual(subnet_host("192.168.41.0/24", 2), "192.168.41.2")
        self.assertEqual(subnet_host("192.168.41.0/24", 254), "192.168.41.254")
        self.assertEqual(subnet_host("10.0.0.16/28", 14), "10.0.0.30")

    def test_network_gateway_broadcast_and_outside_hosts_are_refused(self) -> None:
        for host in (0, 1, 255, 256, -3):
            with self.subTest(host=host), self.assertRaises(ValueError):
                subnet_host("192.168.41.0/24", host)
        with self.assertRaises(ValueError):
            subnet_host("10.0.0.16/28", 15)

    def test_a_host_that_is_no_integer_is_refused(self) -> None:
        for host in ("250", 250.0, None, True):
            with self.subTest(host=host), self.assertRaises(TypeError):
                subnet_host("192.168.41.0/24", host)

    def test_a_bad_subnet_is_refused(self) -> None:
        for subnet in ("", "192.168.41.1/24", "fd3c:9a51:7e02::/64", "janus"):
            with self.subTest(subnet=subnet), self.assertRaises(ValueError):
                subnet_host(subnet, 250)


if __name__ == "__main__":
    unittest.main()
