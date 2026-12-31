# covers: plugins/filter/source_networks.py
from __future__ import annotations

import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.source_networks import FilterModule

CONFIG_PATH = "server.allowed_networks"
REPORTED_AS = "SAMPLE_NETWORKS"


def resolve(networks: object) -> list[str]:
    """Args:
    networks: the declared value.
    """
    return FilterModule().filters()["source_networks"](
        networks, CONFIG_PATH, REPORTED_AS
    )


class TestSourceNetworks(unittest.TestCase):
    def test_an_empty_list_resolves_to_no_network(self) -> None:
        self.assertEqual(resolve([]), [])

    def test_every_entry_becomes_a_block_in_declared_order(self) -> None:
        self.assertEqual(
            resolve(["203.0.113.0/24", "2001:db8::/48", "198.51.100.7"]),
            ["203.0.113.0/24", "2001:db8::/48", "198.51.100.7/32"],
        )

    def test_spellings_of_one_network_resolve_once(self) -> None:
        self.assertEqual(
            resolve(["2001:db8::1", "2001:0db8::1/128", " 2001:db8::1 "]),
            ["2001:db8::1/128"],
        )

    def test_a_malformed_value_fails_and_names_the_setting(self) -> None:
        for value in (
            "203.0.113.0/24",
            None,
            ["all"],
            ["203.0.113.7/24"],
            ["auth.example.com"],
            [""],
            [42],
            ["fe80::1%eth0"],
            ["fe80::%eth0/64"],
        ):
            with (
                self.subTest(value=value),
                self.assertRaises(AnsibleFilterError) as caught,
            ):
                resolve(value)
            self.assertTrue(
                str(caught.exception).startswith(f"{REPORTED_AS}: {CONFIG_PATH} ")
            )


if __name__ == "__main__":
    unittest.main()
