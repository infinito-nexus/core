"""Bridgy Fed's gunicorn listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds


def _bind_lines(dual: bool) -> list[str]:
    rendered = render_binds("web-app-bridgy-fed", "env.j2", dual, container_port=8080)
    return [line for line in rendered.splitlines() if line.startswith("BRIDGY_BIND=")]


class TestGunicornFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_bind_of_the_image(self) -> None:
        self.assertEqual([], _bind_lines(dual=False))

    def test_a_dual_stack_network_opens_one_socket_for_both_families(self) -> None:
        self.assertEqual(["BRIDGY_BIND=[::]:8080"], _bind_lines(dual=True))


if __name__ == "__main__":
    unittest.main()
