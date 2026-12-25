from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

TASKS = load_yaml_str(
    read_text(str(PROJECT_ROOT / "roles/sys-svc-compose/tasks/03_repository.yml"))
)
GIT = "git"
SLURP = "ansible.builtin.slurp"
ASSERT = "ansible.builtin.assert"


FOREIGN_BASES = "compose_repository_foreign_bases"


def _index(module: str) -> int:
    return next(index for index, task in enumerate(TASKS) if module in task)


def _bases_check_index() -> int:
    return next(
        index
        for index, task in enumerate(TASKS)
        if ASSERT in task and FOREIGN_BASES in task.get("vars", {})
    )


class TestRepositoryBuildBases(unittest.TestCase):
    def test_the_guard_reads_and_checks_the_clone_after_the_pull(self):
        self.assertLess(_index(GIT), _index(SLURP))
        self.assertLess(_index(SLURP), _bases_check_index())
        slurp, check = TASKS[_index(SLURP)], TASKS[_bases_check_index()]
        self.assertIn(slurp["register"], check["vars"][FOREIGN_BASES])
        self.assertNotIn("notify", slurp)


if __name__ == "__main__":
    unittest.main()
