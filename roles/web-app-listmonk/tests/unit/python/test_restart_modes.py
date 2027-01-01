# covers: roles/web-app-listmonk/tasks/utils/mcp.yml
from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TASKS_MCP

TASKS = PROJECT_ROOT / "roles" / "web-app-listmonk" / ROLE_FILE_TASKS_MCP
CHANGED = "listmonk_mcp_identity.changed"


def _restarts(mode: str) -> list[tuple[str, str]]:
    """
    Args:
        mode: the deployment mode.

    Returns:
        The commands that make Listmonk read a changed API user, by their verb, and
        the host each one runs on.
    """
    given = {
        "IS_COMPOSE_MODE": mode == COMPOSE,
        "IS_SWARM_MODE": mode == SWARM,
        "IS_KUBERNETES_MODE": mode == KUBERNETES,
        "IS_CLUSTER_MODE": mode != COMPOSE,
        "STACK_HOST": "stack-host",
        "LISTMONK_IDENTITY_HOST_NODE": "host-of-the-container",
    }
    evaluate = Environment(undefined=StrictUndefined, autoescape=True)
    (steps,) = (
        task["block"]
        for task in load_yaml_any(str(TASKS))
        if task.get("when") == CHANGED
    )
    commands = (
        (
            step["ansible.builtin.command"],
            evaluate.from_string(step["delegate_to"]).render(**given),
        )
        for step in steps
        if evaluate.compile_expression(step["when"])(**given)
    )
    return [
        (
            " ".join(command["argv"][:2])
            if isinstance(command, dict)
            else " ".join(command.split()[:3]),
            host,
        )
        for command, host in commands
    ]


class TestRestartModes(unittest.TestCase):
    def test_one_command_per_mode_restarts_the_app_on_its_host(self) -> None:
        for mode, *restart in (
            (COMPOSE, "container restart", "host-of-the-container"),
            (SWARM, "container service update", "stack-host"),
            (KUBERNETES, "container service update", "stack-host"),
        ):
            with self.subTest(mode):
                self.assertEqual(_restarts(mode), [tuple(restart)])


if __name__ == "__main__":
    unittest.main()
