from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

LDAP_SETUP = PROJECT_ROOT / "roles" / "web-app-gitea" / "tasks" / "setup" / "ldap.yml"


def _tasks(path) -> list[dict]:
    return DataLoader().load_from_file(str(path), trusted_as_template=True)


def _index(tasks: list[dict], predicate) -> int:
    return next(index for index, task in enumerate(tasks) if predicate(task))


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_ldap_drift_reads_the_kept_source_before_the_write(self) -> None:
        tasks = _tasks(LDAP_SETUP)
        plan = _index(tasks, lambda task: "gitea_ldap_source_plan" in str(task))
        drift = _index(tasks, lambda task: "setup/drift.yml" in str(task))
        writes = [
            index
            for index, task in enumerate(tasks)
            if "add-ldap" in str(task) or "update-ldap" in str(task)
        ]
        self.assertLess(plan, drift)
        self.assertLess(drift, min(writes))


if __name__ == "__main__":
    unittest.main()
