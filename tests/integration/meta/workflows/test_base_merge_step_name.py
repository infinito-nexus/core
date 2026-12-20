from __future__ import annotations

import unittest
from typing import Any

from cli.contributing.update.branch.github import MAIN_MERGED_STEP
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

VALIDATION = PROJECT_ROOT / ".github" / "workflows" / "call-validation.yml"
ASSERTION = "scripts/git/assert/main_merged.sh"


def assertion_step_names(document: Any) -> list[str]:
    return [
        step.get("name")
        for job in (document.get("jobs") or {}).values()
        if isinstance(job, dict)
        for step in job.get("steps") or []
        if isinstance(step, dict) and ASSERTION in str(step.get("run", ""))
    ]


class TestBaseMergeStepName(unittest.TestCase):
    def test_the_step_running_the_assertion_carries_the_name_the_cli_reads(self):
        self.assertEqual(
            assertion_step_names(load_yaml_any(VALIDATION)), [MAIN_MERGED_STEP]
        )

    def test_a_step_of_that_name_running_something_else_is_not_counted(self):
        document = {
            "jobs": {"x": {"steps": [{"name": MAIN_MERGED_STEP, "run": "true"}]}}
        }
        self.assertEqual(assertion_step_names(document), [])


if __name__ == "__main__":
    unittest.main()
