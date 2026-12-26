"""The push gateway listens on every family of its role network."""

from __future__ import annotations

import ipaddress
import re
import unittest

from tests.utils.templating import render_binds

LOOPBACK = "192.0.2.1"
LISTEN = re.compile(r'^    listen_address = "(.*)"$', re.MULTILINE)


def _listen_addresses(dual: bool) -> list[str]:
    return LISTEN.findall(
        render_binds(
            "web-svc-loki",
            "gateway.alloy.j2",
            dual,
            LOKI_GATEWAY_INTERNAL_PORT=3500,
            NETWORK_LOOPBACK_IPV4=LOOPBACK,
        )
    )


class TestTheGatewayFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_gets_the_ipv4_wildcard(self) -> None:
        self.assertEqual(
            [str(ipaddress.IPv4Address(0)), LOOPBACK], _listen_addresses(dual=False)
        )

    def test_a_dual_stack_network_gets_the_address_go_opens_on_both_families(
        self,
    ) -> None:
        self.assertEqual(["", LOOPBACK], _listen_addresses(dual=True))


if __name__ == "__main__":
    unittest.main()
