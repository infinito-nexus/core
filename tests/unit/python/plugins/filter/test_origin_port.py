# covers: plugins/filter/origin_port.py
import unittest
from http.client import HTTP_PORT, HTTPS_PORT

from ansible.errors import AnsibleFilterError

from plugins.filter.origin_port import FilterModule


class TestOriginPort(unittest.TestCase):
    def setUp(self):
        self.origin_port = FilterModule().filters()["origin_port"]

    def test_an_explicit_port_wins_over_the_scheme_default(self):
        self.assertEqual(self.origin_port("http://openbao.example.onion:8200"), 8200)

    def test_an_https_origin_without_port_uses_the_https_default(self):
        self.assertEqual(self.origin_port("https://openbao.example"), HTTPS_PORT)

    def test_an_http_origin_without_port_uses_the_http_default(self):
        self.assertEqual(self.origin_port("http://openbao.example.onion"), HTTP_PORT)

    def test_a_non_http_scheme_is_refused(self):
        with self.assertRaises(AnsibleFilterError):
            self.origin_port("ftp://openbao.example")

    def test_an_origin_without_host_is_refused(self):
        with self.assertRaises(AnsibleFilterError):
            self.origin_port("https://")


if __name__ == "__main__":
    unittest.main()
