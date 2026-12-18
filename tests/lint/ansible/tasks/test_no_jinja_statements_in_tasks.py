"""Lint: task files hold no Jinja statements; logic lives in a filter or a lookup.

A ``{% if %}``, ``{% for %}`` or ``{% set %}`` inside a task value is code no
test can call. Move it into a filter or lookup plugin, as
``sys-svc-wazuh-agent`` reads its who-data state through
``lookup('wazuh_agent_whodata_state', ...)``. The task files that still carry
one are frozen in ``jinja_statements_baseline.yml``, which may only shrink.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from utils.cache import ROLES_DIR
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml

BASELINE = Path(__file__).with_name("jinja_statements_baseline.yml")
STATEMENT = re.compile(r"\{%-? *(if|for|set) ")


def _offenders() -> set[str]:
    root = ROLES_DIR.parent
    return {
        str(path.relative_to(root))
        for path in ROLES_DIR.glob("*/tasks/**/*.yml")
        if STATEMENT.search(read_text(str(path)))
    }


class TestNoJinjaStatementsInTasks(unittest.TestCase):
    def setUp(self):
        self.baseline = set(load_yaml(str(BASELINE))["files"])
        self.found = _offenders()

    def test_no_task_file_outside_the_baseline_uses_a_jinja_statement(self):
        self.assertEqual(
            sorted(self.found - self.baseline),
            [],
            "move the logic into a filter or lookup plugin and call it from the task",
        )

    def test_the_baseline_names_only_files_that_still_need_it(self):
        self.assertEqual(
            sorted(self.baseline - self.found),
            [],
            f"remove these files from {BASELINE.name}; the baseline may only shrink",
        )


if __name__ == "__main__":
    unittest.main()
