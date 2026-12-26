# covers: tasks/utils/rbac/members.yml tasks/utils/rbac/users.yml
"""Task files without a way for Kubernetes stop with a sentence, not a traceback."""

from __future__ import annotations

import unittest

from tests.utils.ansible_assert import assert_task, holds, message

from . import PROJECT_ROOT

FIRST = {
    "tasks/utils/rbac/members.yml": "🛑 Refuse a mode in which no task reads the "
    "members from the directory yet",
    "tasks/utils/rbac/users.yml": "🛑 Refuse a mode in which no task reads the "
    "accounts of the directory yet",
}
NAMES = {
    "application_id": "web-app-x",
    "rbac_members_application_id": "web-app-x",
    "rbac_members_role": "administrator",
}


class TestKubernetesArm(unittest.TestCase):
    def _holds(self, file: str, kubernetes: bool, groups: list[str]) -> bool:
        return holds(
            assert_task(PROJECT_ROOT / file, FIRST[file]),
            {"IS_KUBERNETES_MODE": kubernetes, "group_names": groups},
        )

    def test_the_other_modes_go_on(self) -> None:
        for file in FIRST:
            with self.subTest(file):
                self.assertTrue(self._holds(file, False, ["svc-db-openldap"]))

    def test_kubernetes_stops_and_says_so(self) -> None:
        for file, name in FIRST.items():
            with self.subTest(file):
                self.assertFalse(self._holds(file, True, ["svc-db-openldap"]))
                said = message(assert_task(PROJECT_ROOT / file, name), NAMES)
                self.assertIn("under Kubernetes yet", said)

    def test_a_cluster_without_a_directory_reads_the_inventory(self) -> None:
        for file in FIRST:
            with self.subTest(file):
                self.assertTrue(self._holds(file, True, []))


if __name__ == "__main__":
    unittest.main()
