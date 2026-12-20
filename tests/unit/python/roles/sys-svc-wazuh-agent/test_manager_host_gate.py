import unittest

import jinja2

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN

from . import ansible_bool

ROLE = PROJECT_ROOT / "roles" / "sys-svc-wazuh-agent"
GATE_VARS = (
    "WAZUH_AGENT_MANAGER_ROLE",
    "WAZUH_AGENT_MANAGER_DEPLOYED",
    "WAZUH_AGENT_MANAGER_LOCAL",
    "WAZUH_AGENT_SWARM_NODE",
    "WAZUH_AGENT_ON_HOST",
)


def _conditions(task):
    if "when" not in task:
        return []
    when = task["when"]
    return [when] if isinstance(when, str) else list(when)


def _flatten(tasks, inherited):
    for task in tasks:
        conditions = [*inherited, *_conditions(task)]
        if "block" in task:
            yield from _flatten(task["block"], conditions)
        else:
            yield {**task, "when": conditions}


class TestAgentOnlyOnTheManagerHost(unittest.TestCase):
    def setUp(self):
        self.env = jinja2.Environment(undefined=jinja2.StrictUndefined)  # noqa: S701 - renders Ansible conditions from YAML, never HTML
        self.env.filters["bool"] = ansible_bool
        self.role_vars = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
        self.tasks = list(_flatten(load_yaml_any(str(ROLE / ROLE_FILE_TASKS_MAIN)), ()))

    def resolve(self, group_names, groups, swarm):
        values = {
            "group_names": group_names,
            "groups": groups,
            "inventory_hostname": "web2",
            "IS_SWARM_MODE": swarm,
            "WAZUH_AGENT_ENABLED": True,
        }
        for name in GATE_VARS:
            values[name] = self.env.from_string(self.role_vars[name]).render(values)
        return values

    def runs(self, task, values):
        return all(
            ansible_bool(self.env.from_string("{{ " + condition + " }}").render(values))
            for condition in task["when"]
            if "run_once" not in condition
        )

    def core_include(self):
        return next(
            task for task in self.tasks if task.get("include_tasks") == "00_core.yml"
        )

    def skip_message(self, values):
        return [
            task["name"]
            for task in self.tasks
            if "ansible.builtin.debug" in task and self.runs(task, values)
        ]

    def test_manager_host_installs_the_agent(self):
        values = self.resolve(
            ["web-app-wazuh", "web-app-pixelfed"],
            {"web-app-wazuh": ["manager"]},
            swarm=False,
        )
        self.assertTrue(self.runs(self.core_include(), values))
        self.assertEqual(self.skip_message(values), [])

    def test_every_swarm_node_installs_an_agent(self):
        values = self.resolve(
            ["svc-swarm-node"],
            {"web-app-wazuh": ["mgr-01"], "svc-swarm-node": ["mgr-01", "web2"]},
            swarm=True,
        )
        self.assertTrue(self.runs(self.core_include(), values))
        self.assertEqual(self.skip_message(values), [])

    def test_each_skip_reason_shows_one_message_of_its_own(self):
        compose_host = self.resolve(
            ["web-app-pixelfed"],
            {"web-app-wazuh": ["manager"], "web-app-pixelfed": ["web2"]},
            swarm=False,
        )
        no_manager = self.resolve(
            ["web-app-pixelfed"], {"web-app-pixelfed": ["web2"]}, swarm=False
        )
        self.assertFalse(self.runs(self.core_include(), compose_host))
        self.assertFalse(self.runs(self.core_include(), no_manager))
        [compose_message] = self.skip_message(compose_host)
        [no_manager_message] = self.skip_message(no_manager)
        self.assertNotEqual(compose_message, no_manager_message)


if __name__ == "__main__":
    unittest.main()
