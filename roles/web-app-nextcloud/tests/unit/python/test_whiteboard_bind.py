# covers: roles/web-app-nextcloud/templates/compose.yml.j2 plugins/lookup/bind_any.py tests/utils/templating.py
"""The Nextcloud whiteboard listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds
from utils.cache.yaml import load_yaml_str

SERVICE = "whiteboard"


def _whiteboard(dual: bool) -> str:
    """Args:
        dual: whether the role network is dual-stack.

    Returns:
        The whiteboard's part of the rendered compose file.
    """
    rendered = render_binds(
        "web-app-nextcloud",
        "compose.yml.j2",
        dual,
        NEXTCLOUD_CRON_SERVICE="cron",
        NEXTCLOUD_WHITEBOARD_ENABLED=True,
        NEXTCLOUD_WHITEBOARD_SERVICE=SERVICE,
    )
    return rendered.partition(f"\n  {SERVICE}:\n")[2].partition("\n  cron:\n")[0]


class TestWhiteboardFollowsTheRoleNetwork(unittest.TestCase):
    def test_a_dual_stack_network_binds_every_family(self) -> None:
        block = _whiteboard(dual=True).partition("    environment:")[2]
        first = block.splitlines()[1]
        self.assertEqual(load_yaml_str(first), {"HOST": "::"})

    def test_an_ipv4_network_keeps_the_image_default(self) -> None:
        block = _whiteboard(dual=False)
        self.assertIn("shm_size: 1g", block)
        self.assertNotIn("environment:", block)


if __name__ == "__main__":
    unittest.main()
