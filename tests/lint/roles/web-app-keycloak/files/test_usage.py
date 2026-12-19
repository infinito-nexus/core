from __future__ import annotations

import importlib
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-keycloak.files.test_usage"
)
usage = _unit.usage
TASKS = PROJECT_ROOT / "roles/web-app-keycloak/tasks/usage.yml"


class UsageTaskTests(unittest.TestCase):
    def setUp(self) -> None:
        (self.task,) = [
            t for t in load_yaml_any(str(TASKS)) if "ansible.builtin.command" in t
        ]

    def test_the_tasks_hand_usage_py_its_request_on_stdin_only(self) -> None:
        self.assertEqual(set(self.task["vars"]["kc_usage_request"]), usage.REQUEST_KEYS)


if __name__ == "__main__":
    unittest.main()
