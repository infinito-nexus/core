# covers: roles/web-app-roulette-wheel/templates/compose.yml.j2
"""The roulette wheel listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE


def _commands(dual: bool) -> list[str]:
    rendered = render_binds(
        "web-app-roulette-wheel",
        ROLE_FILE_TEMPL_COMPOSE.removeprefix("templates/"),
        dual,
    )
    return [line for line in rendered.splitlines() if "command:" in line]


class TestTheWheelFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_command_of_the_image(self) -> None:
        self.assertEqual([], _commands(dual=False))

    def test_a_dual_stack_network_opens_one_socket_for_both_families(self) -> None:
        self.assertEqual(
            [
                '    command: ["npx", "webpack-dev-server", "--host", "::", "--allowed-hosts", "all"]'
            ],
            _commands(dual=True),
        )


if __name__ == "__main__":
    unittest.main()
