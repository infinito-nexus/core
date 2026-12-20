from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "roles.web-app-proxmox.tests.unit.python.test_workspace_role"
)
ROLE = _unit.ROLE
TASKS = load_yaml_any(str(ROLE / "tasks" / "workspace.yml"), default_if_missing=[])


class TestWorkspaceTasks(unittest.TestCase):
    def test_the_secret_goes_to_its_tenant_path_only(self):
        call = next(t for t in TASKS if "ansible.builtin.shell" in t)
        self.assertEqual(
            sorted(call["environment"]),
            sorted(
                re.findall(
                    r"-e (PROXMOX_WORKSPACE_\w+)", call["ansible.builtin.shell"]["cmd"]
                )
            ),
        )


if __name__ == "__main__":
    unittest.main()
