# covers: .github/workflows/entry-push-latest.yml .github/workflows/call-orchestrator.yml .github/workflows/call-validation.yml .github/workflows/call-resolve-priority.yml
from __future__ import annotations

import unittest
from typing import Any

from tests.utils.ci.workflow.expression import evaluate, render
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
RELEASE = "Release version 18.0.0\n\nMerges the release branch"
MERGE = "Merge pull request #1 from acme/fix/x"
IN_LINE = {"chunk_gate": True, "queue_rows": False, "since_release": False}
TOGETHER = {"chunk_gate": False, "queue_rows": True, "since_release": True}


def workflow(name: str) -> dict[str, Any]:
    return load_yaml_any(str(WORKFLOWS / name))


class TestReleasePush(unittest.TestCase):
    def setUp(self) -> None:
        self.jobs = workflow("entry-push-latest.yml")["jobs"]

    def _handed(
        self, *, subject: str, branch: str, tagged: str, switch: str | None
    ) -> dict[str, Any]:
        """
        Args:
            subject: message of the pushed commit.
            branch: the pushed branch.
            tagged: what the tag step answers, ``true`` or ``false``.
            switch: value of ``CI_RELEASE_SIDE_BY_SIDE``, ``None`` when unset.

        Returns:
            What the run hands to the orchestrator and to the priority job.
        """
        context: dict[str, Any] = {
            "github": {
                "ref_name": branch,
                "event": {"head_commit": {"message": subject}},
            },
            "vars": {} if switch is None else {"CI_RELEASE_SIDE_BY_SIDE": switch},
            "steps": {"pick": {"outputs": {"is_version": tagged}}},
        }
        outputs = {
            name: render(value, context)
            for name, value in self.jobs["detect-release"]["outputs"].items()
        }
        answers = {"detect-release": {"outputs": outputs}}
        return {
            name: self._read(job, name, answers)
            for job, name in (
                ("ci-orchestrator", "chunk_gate"),
                ("ci-orchestrator", "queue_rows"),
                ("resolve-priority", "since_release"),
            )
        }

    def _read(self, job: str, name: str, answers: dict[str, Any]) -> Any:
        seen = {key: answers[key] for key in answers if key in self.jobs[job]["needs"]}
        return evaluate(self.jobs[job]["with"][name], {"needs": seen})

    def test_only_a_release_push_to_main_starts_every_batch_together(self) -> None:
        for subject, branch, tagged, expected in (
            (RELEASE, "main", "false", TOGETHER),
            (RELEASE, "main", "true", TOGETHER),
            (MERGE, "main", "true", TOGETHER),
            (MERGE, "main", "false", IN_LINE),
            (f"Revert '{RELEASE}'", "main", "false", IN_LINE),
            (RELEASE, "chore/release-18", "false", IN_LINE),
            (MERGE, "feature/x", "true", IN_LINE),
        ):
            with self.subTest(subject=subject, branch=branch, tagged=tagged):
                self.assertEqual(
                    self._handed(
                        subject=subject, branch=branch, tagged=tagged, switch=None
                    ),
                    expected,
                )

    def test_only_the_word_false_puts_the_batches_in_line_again(self) -> None:
        for switch, expected in (
            (None, TOGETHER),
            ("", TOGETHER),
            ("true", TOGETHER),
            ("false", IN_LINE),
        ):
            for tagged in ("true", "false"):
                with self.subTest(switch=switch, tagged=tagged):
                    self.assertEqual(
                        self._handed(
                            subject=RELEASE,
                            branch="main",
                            tagged=tagged,
                            switch=switch,
                        ),
                        expected,
                    )

    def test_the_answer_reaches_the_planner_and_the_priority_script(self) -> None:
        planner = workflow("call-orchestrator.yml")["jobs"]["validate-selection"]
        named = self._step("call-validation.yml", "INPUT_QUEUE_ROWS")
        resolved = self._step("call-resolve-priority.yml", "SINCE_RELEASE")
        for value in (True, False):
            with self.subTest(value=value):
                inputs = {"inputs": {"queue_rows": value, "since_release": value}}
                self.assertIs(evaluate(planner["with"]["queue_rows"], inputs), value)
                self.assertEqual(render(named, inputs), str(value).lower())
                self.assertEqual(render(resolved, inputs), str(value).lower())

    def _step(self, name: str, variable: str) -> str:
        [found] = [
            step["env"][variable]
            for job in workflow(name)["jobs"].values()
            for step in job.get("steps", [])
            if variable in step.get("env", {})
        ]
        return found


if __name__ == "__main__":
    unittest.main()
