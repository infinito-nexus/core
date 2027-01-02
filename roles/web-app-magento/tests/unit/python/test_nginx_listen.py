# covers: roles/web-app-magento/templates/nginx-default.conf.j2
"""Magento's nginx listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds


def _listens(dual: bool) -> list[str]:
    rendered = render_binds(
        "web-app-magento", "nginx-default.conf.j2", dual, MAGENTO_NGINX_PORT=8000
    )
    return [line for line in rendered.splitlines() if "listen" in line]


class TestTheShopFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_single_listen(self) -> None:
        self.assertEqual(["  listen 8000;"], _listens(dual=False))

    def test_a_dual_stack_network_adds_the_ipv6_listen(self) -> None:
        self.assertEqual(["  listen 8000;", "  listen [::]:8000;"], _listens(dual=True))


if __name__ == "__main__":
    unittest.main()
