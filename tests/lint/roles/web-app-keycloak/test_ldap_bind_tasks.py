from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROUTINES = (
    PROJECT_ROOT / "roles/web-app-keycloak" / "tasks/03_manager_ops/update_routines.yml"
)
BIND_INCLUDE = "tasks/update/03_ldap/bind.yml"
SHARED_INCLUDE = "tasks/update/03_ldap/shared.yml"
REQUIRED_ACTIONS = "tasks/update/12_required_actions.yml"
FEDERATION_READS = (
    "tasks/update/14_email_policy.yml",
    "tasks/update/06_users/email/federated.yml",
    "tasks/update/06_users/email/verified.yml",
)


def include_paths(tasks: list[dict]) -> list[str]:
    """
    Args:
        tasks: the update routines, in include order.

    Returns:
        One include path per task.
    """
    return [str(task.get("include_tasks", "")) for task in tasks]


def position(tasks: list[dict], suffix: str) -> int:
    """
    Args:
        tasks: the update routines, in include order.
        suffix: the role-relative path of the included file.

    Returns:
        The index of the first matching include.
    """
    return next(
        i
        for i, path in enumerate(str(task.get("include_tasks", "")) for task in tasks)
        if path.endswith(suffix)
    )


def bind_precedes_reads(tasks: list[dict]) -> bool:
    """
    Args:
        tasks: the update routines, in include order.

    Returns:
        True when the bind include sits before every federation read.
    """
    bind = position(tasks, BIND_INCLUDE)
    reads = [
        i
        for i, path in enumerate(include_paths(tasks))
        if path.endswith(FEDERATION_READS)
    ]
    return len(reads) == len(FEDERATION_READS) and all(bind < i for i in reads)


class TestLdapBindOrder(unittest.TestCase):
    def setUp(self):
        self.tasks = load_yaml_any(str(ROUTINES))

    def test_the_bind_converges_before_every_read_through_the_federation(self):
        self.assertTrue(bind_precedes_reads(self.tasks))

    def test_a_bind_after_the_directory_trust_fails_the_check(self):
        bind = self.tasks[position(self.tasks, BIND_INCLUDE)]
        moved = [task for task in self.tasks if task is not bind] + [bind]
        self.assertFalse(bind_precedes_reads(moved))

    def test_the_required_actions_still_converge_first(self):
        self.assertLess(
            position(self.tasks, REQUIRED_ACTIONS),
            position(self.tasks, BIND_INCLUDE),
        )

    def test_the_bind_runs_under_the_gate_of_the_shared_federation(self):
        self.assertEqual(
            self.tasks[position(self.tasks, BIND_INCLUDE)]["when"],
            self.tasks[position(self.tasks, SHARED_INCLUDE)]["when"],
        )


if __name__ == "__main__":
    unittest.main()
