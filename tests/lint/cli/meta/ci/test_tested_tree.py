# covers: cli/meta/ci/tested_tree/rules.py .github/workflows/call-lint.yml .github/workflows/call-test.yml .github/workflows/entry-pr-change-orchestrate.yml .github/workflows/call-orchestrator.yml .github/workflows/call-images-build-ci.yml
from __future__ import annotations

import unittest
from typing import Any

from cli.meta.ci.tested_tree import rules
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any


def jobs_of(workflow: str) -> dict[str, Any]:
    return load_yaml_any(str(PROJECT_ROOT / workflow))["jobs"]


def shown(job_id: str, job: dict[str, Any]) -> str:
    return job.get("name", job_id)


class TestJobNames(unittest.TestCase):
    def setUp(self) -> None:
        [(self.caller_id, self.caller)] = [
            (job_id, job)
            for job_id, job in jobs_of(rules.ENTRY).items()
            if job.get("uses", "").endswith("/call-orchestrator.yml")
        ]
        self.called = jobs_of(self.caller["uses"])

    def test_the_pull_request_run_shows_the_orchestrator_under_its_name(self) -> None:
        self.assertEqual(shown(self.caller_id, self.caller), rules.ORCHESTRATOR)
        self.assertIn(f"event_name == '{rules.EVENT}'", self.caller["if"])

    def test_every_group_is_shown_under_its_name_and_calls_its_file(self) -> None:
        for group, workflow in rules.GROUPS.items():
            with self.subTest(group=group):
                self.assertEqual(shown(group, self.called[group]), group)
                self.assertEqual(self.called[group]["uses"].rsplit("/", 1)[1], workflow)

    def test_the_recorder_is_the_job_that_writes_the_digests_down(self) -> None:
        [recorder] = [
            shown(job_id, job)
            for job_id, job in jobs_of(self.called["build-ci-images"]["uses"]).items()
            if any("manifest_all.sh" in step.get("run", "") for step in job["steps"])
        ]
        self.assertEqual(
            rules.RECORDER, f"{rules.ORCHESTRATOR} / build-ci-images / {recorder}"
        )

    def test_every_step_the_rules_judge_is_a_step_of_lint_or_tests(self) -> None:
        shown_steps = {
            step["name"]
            for group in ("lint", "test")
            for job in jobs_of(self.called[group]["uses"]).values()
            for step in job["steps"]
        }
        self.assertLessEqual(set(rules.STEPS), shown_steps)

    def test_every_job_that_can_render_sample_roles_does_it_in_a_judged_step(
        self,
    ) -> None:
        for group in ("lint", "test"):
            rendering = [
                step["name"]
                for job in jobs_of(self.called[group]["uses"]).values()
                for step in job["steps"]
                if "role-skeleton-samples" in step.get("run", "")
            ]
            with self.subTest(group=group):
                self.assertEqual(len(rendering), 1)
                self.assertEqual(rules.STEPS[rendering[0]][0], "skipped")


if __name__ == "__main__":
    unittest.main()
