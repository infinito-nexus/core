"""Mastodon's web and streaming servers listen on every family of the role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds


def _bind_lines(dual: bool) -> list[str]:
    rendered = render_binds("web-app-mastodon", "env.j2", dual)
    return [
        line for line in rendered.splitlines() if line.startswith(("BIND=", "BINDING="))
    ]


class TestMastodonFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_bind_of_the_image(self) -> None:
        self.assertEqual([], _bind_lines(dual=False))

    def test_a_dual_stack_network_opens_one_socket_for_both_families(self) -> None:
        self.assertEqual(["BINDING=[::]", "BIND=[::]"], _bind_lines(dual=True))


if __name__ == "__main__":
    unittest.main()
