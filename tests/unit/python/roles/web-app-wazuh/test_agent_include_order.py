import unittest

import jinja2

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

AGENT_ROLE = "sys-svc-wazuh-agent"
MANAGER_ROLE = "web-app-wazuh"
BACKEND_HOOK = PROJECT_ROOT / "roles" / AGENT_ROLE / "tasks" / "hooks" / "backend.yml"
MAIN_INCLUDE = f"{{{{ role_path }}}}/{ROLE_FILE_TASKS_MAIN}"
WAZUH_TASKS = PROJECT_ROOT / "roles" / MANAGER_ROLE / "tasks" / "00_core.yml"


def agent_includes(tasks):
    return [
        index
        for index, task in enumerate(tasks)
        if (task.get("include_role") or {}).get("name") == AGENT_ROLE
    ]


def runs(task, group_names):
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)  # noqa: S701 - renders Ansible conditions from YAML, never HTML
    env.filters["bool"] = bool
    env.globals["lookup"] = lambda _kind, _app, _path, enabled: enabled
    values = {
        "application_id": "web-app-a",
        "group_names": group_names,
        "WAZUH_AGENT_MANAGER_ROLE": MANAGER_ROLE,
    }
    return all(
        env.from_string("{{ " + condition + " }}").render(values) == "True"
        for condition in task["when"]
    )


class TestAgentIncludeOrder(unittest.TestCase):
    def test_backend_hook_skips_the_agent_on_the_manager_host(self):
        tasks = load_yaml_any(str(BACKEND_HOOK))
        [include] = [
            task for task in tasks if task.get("include_tasks") == MAIN_INCLUDE
        ]
        self.assertTrue(runs(include, ["web-app-a"]))
        self.assertFalse(runs(include, ["web-app-a", MANAGER_ROLE]))

    def test_manager_loads_the_agent_after_pre_registration(self):
        tasks = load_yaml_any(str(WAZUH_TASKS))
        [include] = agent_includes(tasks)
        [registration] = [
            index
            for index, task in enumerate(tasks)
            if isinstance(task.get("include_tasks"), dict)
            and task["include_tasks"].get("file") == "02_agents.yml"
        ]
        self.assertLess(registration, include)
        self.assertNotIn("when", tasks[include])


if __name__ == "__main__":
    unittest.main()
