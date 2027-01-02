from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

FEDERATION_TASKS = (
    PROJECT_ROOT / "roles/svc-net-platform-monitoring/tasks/04_federation.yml"
)


class FederationTasksTests(unittest.TestCase):
    def test_a_workspace_worker_never_federates(self):
        tasks = load_yaml_any(str(FEDERATION_TASKS))
        env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        env.filters["bool"] = bool

        def runs(task, **facts):
            conditions = task.get("when") or []
            conditions = conditions if isinstance(conditions, list) else [conditions]
            return all(env.compile_expression(c)(**facts) for c in conditions)

        refusal = next(task for task in tasks if "ansible.builtin.fail" in task)
        edit = next(task for task in tasks if "ansible.builtin.script" in task)
        for workspace, host, federated, refused, edits in (
            ("ws", "worker", True, True, False),
            ("ws", "worker", False, False, False),
            ("ws", "manager", True, False, True),
            ("", "worker", True, False, True),
        ):
            facts = {
                "PLATFORM_MONITORING_WORKSPACE": workspace,
                "PLATFORM_MONITORING_FEDERATED": federated,
                "inventory_hostname": host,
                "STACK_HOST": "manager",
            }
            with self.subTest(**facts):
                self.assertEqual(runs(refusal, **facts), refused)
                self.assertEqual(runs(edit, **facts), edits)


if __name__ == "__main__":
    unittest.main()
