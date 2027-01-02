# covers: .github/workflows/**
"""A job of a pull request with a time limit ends with the time limit warning."""

from __future__ import annotations

import unittest
from typing import ClassVar

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
ENTRY = "entry-pr-change-orchestrate.yml"
LOCAL = "./.github/workflows/"
COMMAND = "python3 -m utils.github.time_limit"


def started_by(entry: str) -> list[str]:
    """
    Args:
        entry: the file name of a workflow.

    Returns:
        That file name and those of every reusable workflow its jobs reach.
    """
    reached: list[str] = []
    pending = [entry]
    while pending:
        name = pending.pop()
        if name in reached:
            continue
        reached.append(name)
        for job in load_yaml_any(str(WORKFLOWS / name))["jobs"].values():
            called = str(job.get("uses", ""))
            if called.startswith(LOCAL):
                pending.append(called.removeprefix(LOCAL))
    return sorted(reached)


def problem(workflow: str, job: dict) -> str | None:
    """
    Args:
        workflow: the file name of the workflow.
        job: one of its jobs.

    Returns:
        What is wrong with the last step of the job, ``None`` when the job
        warns or needs no warning.
    """
    steps = job.get("steps", [])
    if "timeout-minutes" not in job or not any(
        str(step.get("uses", "")).startswith("actions/checkout@") for step in steps
    ):
        return None
    last = steps[-1]
    if last.get("run") != f"{COMMAND} {workflow}":
        return f"its last step has to run `{COMMAND} {workflow}`"
    if last.get("if") != "always()" or last.get("continue-on-error") is not True:
        return "the warning needs `if: always()` and `continue-on-error: true`"
    return None


class TestJobWarnsBeforeItsLimit(unittest.TestCase):
    def test_every_limited_job_of_a_pull_request_ends_with_the_warning(self) -> None:
        reached = started_by(ENTRY)
        self.assertIn("call-test.yml", reached)
        problems = [
            f".github/workflows/{name}: job {job}: {found}"
            for name in reached
            for job, declared in load_yaml_any(str(WORKFLOWS / name))["jobs"].items()
            if (found := problem(name, declared))
        ]
        self.assertEqual([], problems, "\n" + "\n".join(problems))


class TestProblem(unittest.TestCase):
    CHECKOUT: ClassVar[dict] = {"uses": "actions/checkout@v7.0.0"}
    WARNING: ClassVar[dict] = {
        "if": "always()",
        "continue-on-error": True,
        "run": f"{COMMAND} example.yml",
    }

    def _problem(self, *steps: dict, **job: object) -> str | None:
        return problem("example.yml", {"steps": list(steps), **job})

    def test_a_limited_job_without_the_warning_is_reported(self) -> None:
        limited = {"timeout-minutes": 30}
        self.assertIn("last step", self._problem(self.CHECKOUT, **limited) or "")
        self.assertIsNone(self._problem(self.CHECKOUT, self.WARNING, **limited))

    def test_a_warning_that_names_another_workflow_is_reported(self) -> None:
        other = {**self.WARNING, "run": f"{COMMAND} other.yml"}
        found = self._problem(self.CHECKOUT, other, **{"timeout-minutes": 30})
        self.assertIn("example.yml", found or "")

    def test_a_warning_that_a_red_job_skips_is_reported(self) -> None:
        for key in ("if", "continue-on-error"):
            with self.subTest(missing=key):
                step = {k: v for k, v in self.WARNING.items() if k != key}
                found = self._problem(self.CHECKOUT, step, **{"timeout-minutes": 30})
                self.assertIn("always()", found or "")

    def test_a_job_without_a_limit_or_without_the_repository_needs_none(self) -> None:
        self.assertIsNone(self._problem(self.CHECKOUT))
        self.assertIsNone(self._problem({"run": "true"}, **{"timeout-minutes": 5}))


if __name__ == "__main__":
    unittest.main()
