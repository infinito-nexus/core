import unittest

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles/svc-db-openldap/tasks"
USERS = load_yaml_any(str(TASKS / "04_users.yml"))
RENAMES_FILE = "_user_renames.yml"
INCLUDE = "ansible.builtin.include_tasks"


def _include_file(task):
    include = task.get(INCLUDE)
    return include.get("file") if isinstance(include, dict) else include


def _includes():
    return [
        index for index, task in enumerate(USERS) if _include_file(task) == RENAMES_FILE
    ]


def _entries(state):
    return next(
        index
        for index, task in enumerate(USERS)
        if task.get("ldap_entries", {}).get("state") == state
    )


def _index(tasks, module):
    return next(index for index, task in enumerate(tasks) if module in task)


class TestUserRenameTasks(unittest.TestCase):
    def test_entries_move_before_any_user_entry_is_created(self):
        self.assertLess(_includes()[0], _entries("create"))

    def test_group_values_are_repointed_again_once_the_entries_exist(self):
        self.assertGreater(len(_includes()), 1)
        self.assertLess(_entries("create"), _includes()[1])
        self.assertLess(_includes()[1], _index(USERS, "ldap_passwords"))

    def test_the_single_login_is_enforced_after_the_last_move(self):
        exact = _entries("exact")
        self.assertLess(_includes()[1], exact)


if __name__ == "__main__":
    unittest.main()
