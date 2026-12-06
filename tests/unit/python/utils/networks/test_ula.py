import unittest

from utils.networks.ula import ula_prefix_error


class TestUlaPrefixError(unittest.TestCase):
    def test_a_random_local_48_is_accepted(self):
        for prefix in ("fd3c:9a51:7e02::/48", "fdff:ffff:ffff::/48"):
            with self.subTest(prefix=prefix):
                self.assertIsNone(ula_prefix_error(prefix))

    def test_the_all_zero_global_id_is_refused(self):
        self.assertIn("random global ID", ula_prefix_error("fd00::/48"))

    def test_a_wrong_length_is_refused(self):
        for prefix in ("fd3c:9a51:7e02::/56", "fd3c:9a51::/32", "fd3c:9a51:7e02::/64"):
            with self.subTest(prefix=prefix):
                self.assertIn("is not a /48", ula_prefix_error(prefix))

    def test_a_prefix_outside_the_local_ula_half_is_refused(self):
        for prefix in ("fc3c:9a51:7e02::/48", "2001:db8:1::/48", "fe80:1:2::/48"):
            with self.subTest(prefix=prefix):
                self.assertIn("lies outside fd00::/8", ula_prefix_error(prefix))

    def test_an_ipv4_network_is_refused(self):
        self.assertIn("is not IPv6", ula_prefix_error("10.192.0.0/12"))

    def test_host_bits_are_refused(self):
        self.assertIn("is no network", ula_prefix_error("fd3c:9a51:7e02::1/48"))

    def test_garbage_and_empty_are_refused(self):
        self.assertIn("is no network", ula_prefix_error("fd3c::zz/48"))
        self.assertEqual(ula_prefix_error(""), "NETWORK_ULA_PREFIX is empty")


if __name__ == "__main__":
    unittest.main()
