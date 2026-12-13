from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = (
    PROJECT_ROOT / "roles" / "web-app-gitlab" / "tasks" / "utils" / "platform_admin.yml"
)
SECRET_READS = re.compile(r"IFS= read -r (\w+)")


def _shell_task() -> dict:
    return next(
        task for task in load_yaml_any(str(TASKS)) if "ansible.builtin.shell" in task
    )


class TestRunnerSecrets(unittest.TestCase):
    def test_every_read_is_checked_for_an_empty_value_before_the_exec(self) -> None:
        host = _shell_task()["ansible.builtin.shell"]["cmd"].split("container exec")[0]
        for read in SECRET_READS.finditer(host):
            self.assertIn(f'"${{{read.group(1)}:?', host[read.end() :], read.group(1))


if __name__ == "__main__":
    unittest.main()
