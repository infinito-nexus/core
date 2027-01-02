# covers: plugins/filter/ip_global.py
import unittest

from plugins.filter.ip_global import FilterModule, is_global_ip


class TestIsGlobalIp(unittest.TestCase):
    def test_filter_registered(self):
        self.assertIs(FilterModule().filters()["is_global_ip"], is_global_ip)

    def test_global_addresses(self):
        for value in ("2620:0:862:ed1a::1", "91.198.174.192", " 2a01:4f8::1 "):
            with self.subTest(value=value):
                self.assertTrue(is_global_ip(value))

    def test_non_global_addresses(self):
        for value in (
            None,
            "",
            "   ",
            "::1",
            "::",
            "fd12:3456:789a::1",
            "fe80::1",
            "2001:db8::1",
            "::ffff:91.198.174.192",
            "127.0.0.1",
            "10.0.0.1",
            "172.30.0.10",
            "192.168.1.1",
            "100.64.0.1",
            "2606:4700::/32",
            "ff02::1",
            "ff0e::1",
            "224.0.0.1",
            "239.1.1.1",
            "not-an-address",
            42,
        ):
            with self.subTest(value=value):
                self.assertFalse(is_global_ip(value))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
