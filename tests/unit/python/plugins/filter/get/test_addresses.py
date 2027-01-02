# covers: plugins/filter/get/addresses.py
import unittest

from plugins.filter.get.addresses import FilterModule


class TestAddressFilters(unittest.TestCase):
    def setUp(self):
        self.filters = FilterModule().filters()

    def test_the_container_range_leaves_the_gateway_out(self):
        self.assertEqual(
            self.filters["container_range"]("192.168.105.240/28"),
            "192.168.105.242-192.168.105.254",
        )

    def test_a_turn_peer_is_the_host_its_role_names(self):
        local = {"subnet": "192.168.41.0/24", "turn_peer_host": 250}
        self.assertEqual(
            self.filters["turn_peers"](
                {"media": {"networks": {"local": local}}}, ["media"]
            ),
            [self.filters["subnet_host"](local["subnet"], 250)],
        )

    def test_a_network_becomes_its_first_and_last_address(self):
        self.assertEqual(
            self.filters["cidr_ranges"](["10.0.0.0/8"]), ["10.0.0.0-10.255.255.255"]
        )


if __name__ == "__main__":
    unittest.main()
