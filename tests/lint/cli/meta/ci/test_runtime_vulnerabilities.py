from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml


class TestSyncStepCondition(unittest.TestCase):
    @staticmethod
    def report_job():
        workflow = PROJECT_ROOT / ".github" / "workflows" / "call-orchestrator.yml"
        return load_yaml(str(workflow))["jobs"]["report-main-failures"]

    @staticmethod
    def sync_step(job):
        return next(
            step
            for step in job["steps"]
            if "runtime_vulnerabilities" in step.get("run", "")
        )

    @staticmethod
    def sync_runs(condition, results):
        wanted = re.findall(r"contains\(needs\.\*\.result, '(\w+)'\)", condition)
        return not wanted or any(result in wanted for result in results)

    def test_the_sync_runs_only_after_a_deploy_chunk_ran(self):
        job = self.report_job()
        condition = self.sync_step(job)["if"]
        skipped = ["skipped"] * len(job["needs"])
        self.assertFalse(self.sync_runs(condition, skipped))
        for result in ("success", "failure", "cancelled"):
            self.assertTrue(self.sync_runs(condition, [result, *skipped[1:]]))

    def test_negative_control_an_unguarded_sync_runs_without_any_deploy(self):
        skipped = ["skipped"] * len(self.report_job()["needs"])
        self.assertTrue(self.sync_runs("${{ !cancelled() }}", skipped))


if __name__ == "__main__":
    unittest.main()
