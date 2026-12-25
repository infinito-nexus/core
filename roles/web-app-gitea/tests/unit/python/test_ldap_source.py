from __future__ import annotations

import importlib.util
import unittest

from ansible.errors import AnsibleFilterError

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

APP = "web-app-gitea"
ROLE_DIR = PROJECT_ROOT / "roles" / APP
SETUP_TASKS = ROLE_DIR / "tasks" / "setup" / "ldap.yml"
CLEANUP_TASKS = ROLE_DIR / "tasks" / "cleanup" / "ldap.yml"
PLUGIN = ROLE_DIR / "filter_plugins" / "gitea_ldap_source_plan.py"
_spec = importlib.util.spec_from_file_location("gitea_ldap_source_plan", PLUGIN)
_mod = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_mod)
gitea_ldap_source_plan = _mod.gitea_ldap_source_plan


def role_vars() -> dict:
    return load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_VARS_MAIN)))


class TestLdapSourcePlan(unittest.TestCase):
    def test_no_source_is_added(self) -> None:
        self.assertEqual(gitea_ldap_source_plan([], []), {"keep": "", "delete": []})

    def test_a_single_source_is_updated_without_counting(self) -> None:
        self.assertEqual(gitea_ldap_source_plan(["3"], []), {"keep": "3", "delete": []})

    def test_the_source_users_are_linked_to_is_kept(self) -> None:
        rows = [["1", "0"], ["3", "7"], ["4", "2"]]
        self.assertEqual(
            gitea_ldap_source_plan(["3", "1"], rows), {"keep": "3", "delete": ["1"]}
        )
        rows = [["1", "7"], ["3", "0"], ["4", "2"]]
        self.assertEqual(
            gitea_ldap_source_plan(["3", "1"], rows), {"keep": "1", "delete": ["3"]}
        )

    def test_without_users_the_lowest_id_is_kept(self) -> None:
        rows = [["1", "0"], ["3", "0"], ["4", "2"]]
        self.assertEqual(
            gitea_ldap_source_plan(["3", "1", "10"], [*rows, ["10", "0"]]),
            {"keep": "1", "delete": ["3", "10"]},
        )

    def test_users_on_two_sources_fail_loud(self) -> None:
        rows = [["1", "4"], ["3", "1"]]
        with self.assertRaisesRegex(
            AnsibleFilterError, "id 1: 4 linked, id 3: 1 linked"
        ):
            gitea_ldap_source_plan(["3", "1"], rows)
        with self.assertRaisesRegex(AnsibleFilterError, "move every user"):
            gitea_ldap_source_plan(["3", "1"], rows)

    def test_a_source_the_database_does_not_know_fails_loud(self) -> None:
        with self.assertRaisesRegex(AnsibleFilterError, "no login_source row"):
            gitea_ldap_source_plan(["3", "1"], [["1", "0"]])
        with self.assertRaisesRegex(AnsibleFilterError, "no login_source row"):
            gitea_ldap_source_plan(["3", "1"], [])


if __name__ == "__main__":
    unittest.main()
