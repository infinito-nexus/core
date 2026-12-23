from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

SETUP_TASKS = PROJECT_ROOT / "roles" / "web-app-gitea" / "tasks" / "setup" / "ldap.yml"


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
