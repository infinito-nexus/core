# covers: utils/networks/ula.py
import unittest
import unittest.mock as mock

from utils.networks.ula import generate_ula_prefix, is_local_ula, ula_prefix_error


class TestIsLocalUla(unittest.TestCase):
    def test_an_address_in_fd00_8_is_a_ula(self):
        self.assertTrue(is_local_ula("fd53:73a7:1db0::10"))

    def test_everything_else_is_not(self):
        for value in ("fc00::1", "2a01:4f8::1", "::1", "fe80::1", "10.0.0.1", "", "x"):
            with self.subTest(value=value):
                self.assertFalse(is_local_ula(value))


class TestGenerateUlaPrefix(unittest.TestCase):
    def test_a_generated_prefix_passes_the_validation(self):
        for _ in range(64):
            prefix = generate_ula_prefix()
            with self.subTest(prefix=prefix):
                self.assertIsNone(ula_prefix_error(prefix))

    def test_the_random_bits_become_the_global_id(self):
        with mock.patch("secrets.randbits", return_value=0x3C9A517E02) as randbits:
            self.assertEqual(generate_ula_prefix(), "fd3c:9a51:7e02::/48")
        randbits.assert_called_once_with(40)

    def test_an_all_zero_draw_is_drawn_again(self):
        with mock.patch("secrets.randbits", side_effect=[0, 1]):
            self.assertEqual(generate_ula_prefix(), "fd00:0:1::/48")

    def test_two_prefixes_differ(self):
        self.assertNotEqual(generate_ula_prefix(), generate_ula_prefix())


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
