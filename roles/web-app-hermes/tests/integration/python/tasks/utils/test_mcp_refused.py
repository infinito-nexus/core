# covers: roles/web-app-hermes/** roles/web-app-hermes/tests/integration/*/** utils/**
from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-hermes"
TASKS = ROLE / "tasks/utils/mcp_refused.yml"
REFUSED = (
    "WARNING tools.mcp.client: MCP server '{}' failed initial connection: "
    "credentials rejected, parking until they change (state: connecting → parked): "
    "McpCredentialsRejectedError"
)
LOST = (
    "WARNING tools.mcp.client: MCP server '{}' hit a permanent error, parking until "
    "its credentials change (state: connected → parked): McpCredentialsRejectedError"
)
LATE = (
    "WARNING tools.mcp.client: MCP server '{}' failed initial connection after 3 "
    "attempts, parking until a reconnect is requested (state: connecting → parked)"
)


def restarts(out: str, err: str = "") -> bool:
    """Args:
        out: what the agent logged on its standard output since its start.
        err: what it logged on its standard error.

    Returns:
        Whether the deploy restarts the agent.
    """
    pattern = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[
        "HERMES_MCP_REFUSED_PATTERN"
    ]
    tasks = DataLoader().load_from_file(str(TASKS), trusted_as_template=True)
    return Templar(
        loader=DataLoader(),
        variables={
            "HERMES_MCP_SERVERS": [
                {"id": "web-app-prometheus"},
                {"id": "web-app-gitea"},
            ],
            "HERMES_MCP_REFUSED_PATTERN": trust_as_template(pattern),
            "hermes_mcp_log": {"stdout": out, "stderr": err},
        },
    ).evaluate_conditional(tasks[-1]["when"])


class TestRefused(unittest.TestCase):
    def test_a_server_of_this_deployment_that_refused_is_asked_again(self) -> None:
        for line in (REFUSED, LOST):
            with self.subTest(line=line):
                self.assertTrue(restarts(line.format("web_app_prometheus")))
                self.assertTrue(restarts("", line.format("web_app_gitea")))

    def test_a_server_the_agent_asks_again_by_itself_restarts_nothing(self) -> None:
        self.assertFalse(restarts(LATE.format("web_app_prometheus")))

    def test_a_server_added_by_hand_restarts_nothing(self) -> None:
        self.assertFalse(restarts(REFUSED.format("manual")))

    def test_a_quiet_log_restarts_nothing(self) -> None:
        self.assertFalse(restarts(""))


if __name__ == "__main__":
    unittest.main()
