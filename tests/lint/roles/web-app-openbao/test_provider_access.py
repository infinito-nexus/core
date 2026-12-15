from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"


class TestTheSharedPolicyRetirement(unittest.TestCase):
    def test_the_deploy_runs_it_after_the_workspace_policies(self) -> None:
        path = ROLE_DIR / "tasks/07_workspaces.yml"
        registers = [task.get("register") for task in load_yaml_any(str(path))]
        self.assertLess(
            registers.index("openbao_tenancy_policy"),
            registers.index("openbao_shared_provision_drop"),
        )


if __name__ == "__main__":
    unittest.main()
