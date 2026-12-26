# covers: utils/networks/internal.py
from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_str
from utils.networks.internal import (
    BRIDGE_GATEWAY_MODE_OPTION,
    BRIDGE_MTU_OPTION,
    ISOLATED_GATEWAY_MODE,
    check_internal_name,
    close_networks,
)


class TestInternalNetworks(unittest.TestCase):
    def test_a_bridge_has_no_way_out_and_no_address_on_the_host(self) -> None:
        for mtu, options in ((None, {}), (1400, {BRIDGE_MTU_OPTION: "1400"})):
            with self.subTest(mtu):
                rendered = close_networks(
                    ["networks:"], ("back",), "compose", True, mtu
                )
                self.assertEqual(
                    {
                        "driver": "bridge",
                        "driver_opts": {
                            **options,
                            BRIDGE_GATEWAY_MODE_OPTION: ISOLATED_GATEWAY_MODE,
                        },
                        "internal": True,
                    },
                    load_yaml_str(rendered)["networks"]["back"],
                )

    def test_an_overlay_says_whether_it_is_encrypted(self) -> None:
        for encrypted in (True, False):
            with self.subTest(encrypted):
                rendered = close_networks(["networks:"], ("back",), "swarm", encrypted)
                self.assertEqual(
                    {
                        "driver": "overlay",
                        "driver_opts": {"encrypted": str(encrypted).lower()},
                        "internal": True,
                    },
                    load_yaml_str(rendered)["networks"]["back"],
                )

    def test_a_block_without_a_network_is_left_out(self) -> None:
        self.assertEqual("", close_networks(["networks:"], (), "compose", True))

    def test_a_mode_without_such_networks_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "no branch for .*'kubernetes'"):
            close_networks(["networks:"], ("back",), "kubernetes", True)

    def test_a_name_that_breaks_the_block_is_refused(self) -> None:
        check_internal_name("back-end2")
        for name in ("", "default", "back: {}", "back_end"):
            with self.subTest(name), self.assertRaisesRegex(ValueError, "no valid"):
                check_internal_name(name)


if __name__ == "__main__":
    unittest.main()
