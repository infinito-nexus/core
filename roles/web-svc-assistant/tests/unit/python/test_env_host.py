"""The assistant listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds


def _host_lines(dual: bool) -> list[str]:
    rendered = render_binds("web-svc-assistant", "env.j2", dual)
    return [
        line for line in rendered.splitlines() if line.startswith("ASSISTANT_HOST=")
    ]


class TestTheAssistantFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_bind_of_the_image(self) -> None:
        self.assertEqual([], _host_lines(dual=False))

    def test_a_dual_stack_network_gets_the_host_uvicorn_opens_on_both_families(
        self,
    ) -> None:
        self.assertEqual(["ASSISTANT_HOST="], _host_lines(dual=True))


if __name__ == "__main__":
    unittest.main()
