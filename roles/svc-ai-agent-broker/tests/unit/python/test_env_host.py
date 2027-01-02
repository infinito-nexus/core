"""The agent broker listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds


def _bind_lines(dual: bool) -> list[str]:
    rendered = render_binds("svc-ai-agent-broker", "env.j2", dual)
    return [line for line in rendered.splitlines() if line.startswith("BROKER_HOST=")]


class TestTheBrokerFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_bind_of_the_server(self) -> None:
        self.assertEqual([], _bind_lines(dual=False))

    def test_a_dual_stack_network_opens_one_socket_for_both_families(self) -> None:
        self.assertEqual(["BROKER_HOST=::"], _bind_lines(dual=True))


if __name__ == "__main__":
    unittest.main()
