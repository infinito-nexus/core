"""The orchestrator listens on every family of its role network."""

from __future__ import annotations

import unittest

from tests.utils.templating import render_binds


def _host_lines(dual: bool) -> list[str]:
    rendered = render_binds("svc-ai-agent-orchestrator", "env.j2", dual)
    return [
        line for line in rendered.splitlines() if line.startswith("ORCHESTRATOR_HOST=")
    ]


class TestTheOrchestratorFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_names_no_host(self) -> None:
        self.assertEqual([], _host_lines(dual=False))

    def test_a_dual_stack_network_is_served_on_both_families(self) -> None:
        self.assertEqual(["ORCHESTRATOR_HOST=::"], _host_lines(dual=True))


if __name__ == "__main__":
    unittest.main()
