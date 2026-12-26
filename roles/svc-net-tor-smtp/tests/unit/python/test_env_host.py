"""The SMTP gateway listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds


def _bind_lines(dual: bool) -> list[str]:
    rendered = render_binds("svc-net-tor-smtp", "env.j2", dual)
    return [
        line
        for line in rendered.splitlines()
        if line.startswith("TOR_SMTP_LISTEN_HOST=")
    ]


class TestTheGatewayFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_bind_of_the_gateway(self) -> None:
        self.assertEqual([], _bind_lines(dual=False))

    def test_a_dual_stack_network_gets_the_host_aiosmtpd_opens_on_both_families(
        self,
    ) -> None:
        self.assertEqual(["TOR_SMTP_LISTEN_HOST="], _bind_lines(dual=True))


if __name__ == "__main__":
    unittest.main()
