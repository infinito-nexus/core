from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

LOGIN_HELPERS = ("utils/directory_users.yml", "utils/user_attributes.yml")
OWN_ID = "web-app-keycloak"
INCLUDE_ROLE = "ansible.builtin.include_role"


def walk(tasks):
    for task in tasks or []:
        if not isinstance(task, dict):
            continue
        yield task
        for section in ("block", "rescue", "always"):
            yield from walk(task.get(section))


def login_helper_callers():
    for path in sorted((PROJECT_ROOT / "roles").glob("*/tasks/**/*.yml")):
        for task in walk(load_yaml_any(str(path))):
            include = task.get(INCLUDE_ROLE) or {}
            if include.get("tasks_from") in LOGIN_HELPERS:
                yield path, task


class TestDirectoryUsersHelper(unittest.TestCase):
    def test_the_login_helper_callers_leave_their_application_id_alone(self):
        callers = list(login_helper_callers())
        self.assertTrue(callers)
        for path, task in callers:
            with self.subTest(caller=str(path.relative_to(PROJECT_ROOT))):
                self.assertEqual(task[INCLUDE_ROLE]["name"], OWN_ID)
                self.assertNotIn("application_id", task.get("vars") or {})


if __name__ == "__main__":
    unittest.main()
