from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"


class TestTotpEnforcement(unittest.TestCase):
    def test_required_actions_converge_before_any_user_is_created_or_imported(
        self,
    ) -> None:
        routines = load_yaml_any(
            str(ROLE_DIR / "tasks/03_manager_ops/update_routines.yml")
        )
        includes = [
            str(task.get("include_tasks", ""))
            for routine in routines
            for task in routine.get("block", [routine])
        ]
        required = next(
            i for i, path in enumerate(includes) if "12_required_actions" in path
        )
        creators = [
            i
            for i, path in enumerate(includes)
            if any(step in path for step in ("06_users", "03_ldap", "14_email_policy"))
        ]
        self.assertTrue(creators)
        self.assertLess(required, min(creators))


if __name__ == "__main__":
    unittest.main()
