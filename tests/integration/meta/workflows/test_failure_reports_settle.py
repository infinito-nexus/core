# covers: .github/workflows/call-orchestrator.yml
from __future__ import annotations

import re
import shlex
import unittest
from unittest.mock import patch

from cli.meta.ci import report_failures
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

WORKFLOW = PROJECT_ROOT / ".github/workflows/call-orchestrator.yml"
MODULE = "cli.meta.ci.report_failures"


class TestFailureReportsSettle(unittest.TestCase):
    def setUp(self) -> None:
        job = load_yaml_any(str(WORKFLOW))["jobs"]["report-main-failures"]
        (self.step,) = [
            step for step in job["steps"] if MODULE in step.get("run", "").split()
        ]

    def test_no_condition_keeps_a_green_run_from_the_program(self) -> None:
        self.assertNotIn("if", self.step)

    def test_the_program_accepts_the_command_of_the_workflow(self) -> None:
        argv = shlex.split(re.sub(r"\$\{\{.*?\}\}", "1", self.step["run"]))
        with (
            patch.object(report_failures, "list_jobs", return_value=[]),
            patch.object(report_failures, "settle") as settle,
        ):
            report_failures.main(argv[argv.index(MODULE) + 1 :])
        settle.assert_called_once()


if __name__ == "__main__":
    unittest.main()
