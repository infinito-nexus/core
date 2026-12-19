from __future__ import annotations

import importlib
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-gitea.test_ldap_source"
)
role_vars = _unit.role_vars

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-gitea"
SETUP_TASKS = ROLE_DIR / "tasks" / "setup" / "ldap.yml"
PROVIDER_COLUMN_WIDTH = 25
NAME_COLUMN_WIDTH = 255


class TestLdapSourceDefinition(unittest.TestCase):
    def test_one_fixed_short_name_is_defined_once(self) -> None:
        values = role_vars()
        name = values["GITEA_LDAP_SOURCE_NAME"]
        self.assertLessEqual(len(name), PROVIDER_COLUMN_WIDTH)
        self.assertLessEqual(len(name), NAME_COLUMN_WIDTH)


class TestLdapBindPasswordOffArgv(unittest.TestCase):
    def _manage_tasks(self) -> list[dict]:
        tasks = load_yaml_str(read_text(str(SETUP_TASKS)))
        return [
            task
            for task in tasks
            if "add-ldap" in task.get("shell", "")
            or "update-ldap" in task.get("shell", "")
        ]

    def test_the_host_shell_expands_the_password_only_in_its_empty_guard(self) -> None:
        guard = ': "${GITEA_LDAP_BIND_PASSWORD:?arrived empty on stdin}"'
        tasks = self._manage_tasks()
        self.assertTrue(tasks)
        for task in tasks:
            host, _inner = task["shell"].split("sh -lc '", 1)
            self.assertNotIn("$GITEA_LDAP_BIND_PASSWORD", host.replace(guard, ""))
            self.assertNotIn("${GITEA_LDAP_BIND_PASSWORD", host.replace(guard, ""))


if __name__ == "__main__":
    unittest.main()
