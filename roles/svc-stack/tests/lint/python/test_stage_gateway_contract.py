from __future__ import annotations

import unittest

from jinja2 import Environment, nodes

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

STAGE = PROJECT_ROOT / "roles/web-app-flowise/tasks/utils/stack/stage.yml"
CONTRACT = "roles/svc-ai-litellm/tasks/utils/consumer_contract.yml"
RENDER = "roles/sys-svc-compose/tasks/utils/render_replicated_templates.yml"


def _target(task: dict) -> str:
    """
    Args:
        task: one parsed task.

    Returns:
        The repository path its include_tasks names through
        lookup('path_absolute', ...), else an empty string.
    """
    include = task.get("ansible.builtin.include_tasks")
    if isinstance(include, dict):
        include = include.get("file")
    if not isinstance(include, str):
        return ""
    for call in Environment(autoescape=True).parse(include).find_all(nodes.Call):
        values = [arg.value for arg in call.args if isinstance(arg, nodes.Const)]
        if (
            isinstance(call.node, nodes.Name)
            and call.node.name == "lookup"
            and values[:1] == ["path_absolute"]
        ):
            return "/".join(values[1:])
    return ""


def _contract_and_render(tasks: list) -> tuple[int, int]:
    """
    Args:
        tasks: a parsed stage task list.

    Returns:
        The positions of the gateway contract check and of the build context
        render in it.
    """
    targets = [_target(task) for task in tasks]
    return targets.index(CONTRACT), targets.index(RENDER)


class TestStageGatewayContract(unittest.TestCase):
    def test_each_stage_checks_the_contract_before_it_stages(self) -> None:
        self.assertLess(*_contract_and_render(load_yaml_any(str(STAGE))))

    def test_negative_control_a_render_before_the_contract_check_fails(self) -> None:
        tasks = list(load_yaml_any(str(STAGE)))
        contract, render = _contract_and_render(tasks)
        tasks[contract], tasks[render] = tasks[render], tasks[contract]
        with self.assertRaises(AssertionError):
            self.assertLess(*_contract_and_render(tasks))


if __name__ == "__main__":
    unittest.main()
