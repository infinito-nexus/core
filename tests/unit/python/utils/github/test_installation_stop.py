# covers: utils/github/installation_stop.py cli/meta/ci/report_failures.py cli/administration/deploy/ci/runs.py
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from cli.administration.deploy.ci import runs
from cli.meta.ci import report_failures
from tests.utils.ci.job_names import deploy_job_name
from utils.github.installation_stop import STOP_STEP, WAIT_STEP, conclusion

ROLE = "web-app-matomo"
DEPLOY_STEP = "🚀 Deploy app"


def job(ended: str, *failed: str) -> dict:
    """
    Args:
        ended: how GitHub says the job ended.
        failed: names of the steps that failed.

    Returns:
        A deploy job of :data:`ROLE` as GitHub lists it.
    """
    return {
        "name": deploy_job_name("docker", ROLE),
        "status": "completed",
        "conclusion": ended,
        "html_url": "https://example.invalid/job/1",
        "steps": [{"name": name, "conclusion": "failure"} for name in failed],
    }


class TestInstallationStop(unittest.TestCase):
    def reported(self, *jobs: dict) -> dict:
        listed = "\n".join(json.dumps(job) for job in jobs)
        with patch.object(report_failures, "_gh", return_value=listed):
            return report_failures.failed_roles(
                report_failures.list_jobs("1", "example/core")
            )

    def test_an_ended_installation_counts_as_cancelled(self) -> None:
        for step in (STOP_STEP, WAIT_STEP):
            with self.subTest(step=step):
                self.assertEqual(conclusion(job("failure", step)), "cancelled")
        self.assertEqual(conclusion(job("failure", DEPLOY_STEP)), "failure")
        self.assertEqual(conclusion(job("success")), "success")

    def test_no_issue_blames_a_role_that_was_never_deployed(self) -> None:
        for step in (STOP_STEP, WAIT_STEP):
            with self.subTest(step=step):
                self.assertEqual(self.reported(job("failure", step)), {})
        self.assertEqual(list(self.reported(job("failure", DEPLOY_STEP))), [ROLE])

    def test_a_retrigger_picks_the_role_again(self) -> None:
        ended = runs.parse_role_statuses([job("failure", STOP_STEP)])
        self.assertEqual(runs.failed_roles(ended), [ROLE])
        self.assertEqual(runs.failed_roles(ended, strict=True), [])
        broken = runs.parse_role_statuses([job("failure", DEPLOY_STEP)])
        self.assertEqual(runs.failed_roles(broken, strict=True), [ROLE])


if __name__ == "__main__":
    unittest.main()
