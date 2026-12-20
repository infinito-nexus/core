import importlib
import unittest

_unit = importlib.import_module(
    "roles.web-app-keycloak.tests.unit.python.test_group_grants_by_id"
)
shells = _unit.shells


class TestGroupGrantsById(unittest.TestCase):
    def test_no_grant_names_its_group_by_path(self):
        for task_file in ("09_console_rbac.yml", "10_realm_role_grants.yml"):
            for shell in shells(task_file):
                self.assertNotIn("--gpath", shell, task_file)


if __name__ == "__main__":
    unittest.main()
