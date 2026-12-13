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
USERS_SQL = ROLE_DIR / "files" / "sql" / "auth-source-users.sql"
PLUGIN = ROLE_DIR / "filter_plugins" / "gitea_ldap_source_plan.py"
PROVIDER_COLUMN_WIDTH = 25
NAME_COLUMN_WIDTH = 255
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


class TestLdapSourceDefinition(unittest.TestCase):
    def test_one_fixed_short_name_is_defined_once(self) -> None:
        values = role_vars()
        name = values["GITEA_LDAP_SOURCE_NAME"]
        self.assertNotIn("{{", name)
        self.assertLessEqual(len(name), PROVIDER_COLUMN_WIDTH)
        self.assertLessEqual(len(name), NAME_COLUMN_WIDTH)
        self.assertEqual(
            values["GITEA_LDAP_AUTH_ARGS"][0], '--name "{{ GITEA_LDAP_SOURCE_NAME }}"'
        )

    def test_the_count_matches_the_in_use_check_of_gitea(self) -> None:  # nocheck: test.text-presence -- asserts SQL that runs only in the app database; no hermetic database runner yet  # fmt: skip
        sql = read_text(str(USERS_SQL))
        self.assertIn("u.login_source = s.id", sql)
        self.assertIn("e.login_source_id = s.id", sql)
        self.assertTrue(sql.lstrip().upper().startswith("SELECT "))


class TestLdapBindPasswordOffArgv(unittest.TestCase):
    def _manage_tasks(self) -> list[dict]:
        tasks = load_yaml_str(read_text(str(SETUP_TASKS)))
        return [
            task
            for task in tasks
            if "add-ldap" in task.get("shell", "")
            or "update-ldap" in task.get("shell", "")
        ]

    def test_the_shared_args_carry_no_password(self) -> None:
        self.assertFalse(
            any("bind-password" in arg for arg in role_vars()["GITEA_LDAP_AUTH_ARGS"])
        )

    def test_add_and_update_read_the_password_from_stdin(self) -> None:
        tasks = self._manage_tasks()
        self.assertEqual(len(tasks), 2)
        for task in tasks:
            self.assertEqual(task["args"]["stdin"], "{{ LDAP.BIND_CREDENTIAL }}")
            self.assertEqual(task["no_log"], "{{ MASK_CREDENTIALS_IN_LOGS | bool }}")
            self.assertNotIn("BIND_CREDENTIAL", task["shell"])
            self.assertNotIn("environment", task)
            self.assertIn("IFS= read -r GITEA_LDAP_BIND_PASSWORD", task["shell"])
            self.assertIn("-e GITEA_LDAP_BIND_PASSWORD", task["shell"])
            self.assertIn('--bind-password "$GITEA_LDAP_BIND_PASSWORD"', task["shell"])

    def test_the_host_shell_expands_the_password_only_in_its_empty_guard(self) -> None:
        guard = ': "${GITEA_LDAP_BIND_PASSWORD:?arrived empty on stdin}"'
        for task in self._manage_tasks():
            host, inner = task["shell"].split("sh -lc '", 1)
            self.assertIn(guard, host)
            self.assertNotIn("$GITEA_LDAP_BIND_PASSWORD", host.replace(guard, ""))
            self.assertNotIn("${GITEA_LDAP_BIND_PASSWORD", host.replace(guard, ""))
            self.assertIn('"$GITEA_LDAP_BIND_PASSWORD"', inner)

    def test_the_shared_args_keep_the_inner_quoting_intact(self) -> None:
        self.assertFalse(any("'" in arg for arg in role_vars()["GITEA_LDAP_AUTH_ARGS"]))


if __name__ == "__main__":
    unittest.main()
