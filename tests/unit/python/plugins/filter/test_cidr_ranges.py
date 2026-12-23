# covers: plugins/filter/cidr_ranges.py
import ipaddress
import unittest

from plugins.filter.cidr_ranges import FilterModule, cidr_ranges


class TestCidrRanges(unittest.TestCase):
    def test_filter_registered(self):
        self.assertIs(FilterModule().filters()["cidr_ranges"], cidr_ranges)

    def test_ipv4(self):
        cases = {
            "0.0.0.0/8": "0.0.0.0-0.255.255.255",
            "10.0.0.0/8": "10.0.0.0-10.255.255.255",
            "100.64.0.0/10": "100.64.0.0-100.127.255.255",
            "169.254.0.0/16": "169.254.0.0-169.254.255.255",
            "172.16.0.0/12": "172.16.0.0-172.31.255.255",
        }
        self.assertEqual(cidr_ranges(list(cases)), list(cases.values()))

    def test_ipv6(self):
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

    def test_empty_list(self):
        self.assertEqual(cidr_ranges([]), [])

    def test_host_bits_set_raises(self):
        with self.assertRaises(ValueError):
            cidr_ranges(["10.0.0.1/8"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
