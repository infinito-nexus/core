"""The dashboard listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds
from utils.networks.instances import labelled, network_instances
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

APP = "web-app-dashboard"


def _compose(dual: bool) -> str:
    return render_binds(
        APP,
        ROLE_FILE_TEMPL_COMPOSE.removeprefix("templates/"),
        dual,
        filters={"labelled": labelled},
        DASHBOARD_CONTAINER="dashboard",
        DASHBOARD_INSTANCES=network_instances(["dashboard.example.test"]),
    )


def _host_lines(dual: bool) -> list[str]:
    rendered = render_binds(APP, "env.j2", dual)
    return [line for line in rendered.splitlines() if line.startswith("FLASK_HOST=")]


class TestTheDashboardFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_bind_of_the_image(self) -> None:
        self.assertEqual([], _host_lines(dual=False))
        self.assertNotIn("env_file:", _compose(dual=False))

    def test_a_dual_stack_network_opens_one_socket_for_both_families(self) -> None:
        self.assertEqual(["FLASK_HOST=::"], _host_lines(dual=True))
        self.assertIn("    env_file:\n", _compose(dual=True))


if __name__ == "__main__":
    unittest.main()
