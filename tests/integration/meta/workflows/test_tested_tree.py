# covers: .github/workflows/entry-push-latest.yml .github/workflows/call-images-build-ci.yml .github/workflows/call-orchestrator.yml
from __future__ import annotations

import unittest
from typing import TYPE_CHECKING, Any

from tests.utils.ci.workflow.expression import evaluate, render, truthy
from tests.utils.ci.workflow.graph import (
    CANCELLED,
    FAILURE,
    SKIPPED,
    SUCCESS,
    Played,
    play,
)
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Mapping

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
LOOK_UP = "look-up-tested-tree"
TAKE_OVER = "take-over-tested-tree"
MAIN = "refs/heads/main"
BEFORE = "b" * 40
RELEASE = {
    "detect-release": {"is_version": "true"},
    "release-guard": {"allowed": "true"},
}


def jobs_of(name: str) -> dict[str, Any]:
    return load_yaml_any(str(WORKFLOWS / name))["jobs"]


class TestThePushToMain(unittest.TestCase):
    def setUp(self) -> None:
        self.jobs = jobs_of("entry-push-latest.yml")

    def _started(self, job: str, ref: str, outcomes: dict[str, str]) -> list[str]:
        """
        Args:
            job: id of the job.
            ref: the pushed ref.
            outcomes: how the steps with an id end; a step that did not start
                ends ``skipped``.

        Returns:
            The names of the steps that start.
        """
        steps: dict[str, dict[str, str]] = {}
        started = []
        for step in self.jobs[job]["steps"]:
            context = {
                "github": {"ref": ref},
                "steps": steps,
                "needs": {LOOK_UP: {"outputs": {"run": ""}}},
            }
            runs = truthy(evaluate(step["if"], context))
            if runs:
                started.append(step["name"])
            if "id" in step:
                outcome = outcomes.get(step["id"], SUCCESS) if runs else SKIPPED
                steps[step["id"]] = {"outcome": outcome}
        return started

    def test_the_orchestrator_does_everything_unless_the_images_are_tagged(
        self,
    ) -> None:
        asked = self.jobs["ci-orchestrator"]["with"]["part"]
        for part, expected in (("", "all"), (None, "all"), ("same-tree", "same-tree")):
            with self.subTest(part=part):
                needs = {TAKE_OVER: {"outputs": {"part": part}}}
                self.assertEqual(evaluate(asked, {"needs": needs}), expected)

    def test_the_look_up_only_reads(self) -> None:
        self.assertEqual(set(self.jobs[LOOK_UP]["permissions"].values()), {"read"})

    def test_the_judge_is_the_code_main_had_before_the_push(self) -> None:
        context = {"github": {"event": {"before": BEFORE}, "sha": "c" * 40}}
        for job in (LOOK_UP, TAKE_OVER):
            with self.subTest(job=job):
                refs = [
                    render(step["with"]["ref"], context)
                    for step in self.jobs[job]["steps"]
                    if "checkout" in step.get("uses", "")
                ]
                self.assertEqual(refs, [BEFORE])

    def test_no_step_of_the_judge_can_stop_the_pipeline(self) -> None:
        for job in (LOOK_UP, TAKE_OVER):
            for step in self.jobs[job]["steps"]:
                with self.subTest(job=job, step=step["name"]):
                    self.assertIs(step.get("continue-on-error"), True)

    def test_a_push_to_another_branch_asks_nothing(self) -> None:
        for job in (LOOK_UP, TAKE_OVER):
            with self.subTest(job=job):
                self.assertEqual(self._started(job, "refs/heads/feature/x", {}), [])

    def test_main_always_says_what_happened(self) -> None:
        *_, take_over, excuse = [step["name"] for step in self.jobs[TAKE_OVER]["steps"]]
        for outcomes, said in (
            ({}, take_over),
            ({"judge": "failure"}, excuse),
            ({"take-over": "failure"}, excuse),
        ):
            with self.subTest(outcomes=outcomes):
                self.assertEqual(self._started(TAKE_OVER, MAIN, outcomes)[-1], said)

    def _push(
        self,
        *failing: str,
        cancelled_at: float | None = None,
        said: Mapping[str, Mapping[str, str]] | None = None,
        spoken: tuple[str, ...] = (),
    ) -> Played:
        """
        Args:
            failing: jobs that fail as a whole, as when their runner is lost.
            cancelled_at: the minute somebody cancels the run.
            said: outputs of jobs that differ from those of a plain push.
            spoken: failing jobs that set their outputs before they failed.
        """
        outputs = {
            "run-policy": {"should_run": "true"},
            "detect-release": {"is_version": "false"},
            TAKE_OVER: {"part": "same-tree"},
            **(said or {}),
        }
        silent = set(failing) - set(spoken)
        return play(
            {name: {**job, "name": name} for name, job in self.jobs.items()},
            context={
                "github": {"ref": MAIN, "event": {"before": BEFORE}},
                "inputs": {},
                "vars": {},
            },
            outputs={job: out for job, out in outputs.items() if job not in silent},
            outcome=lambda job, *_: (3, FAILURE if job in failing else SUCCESS),
            cancelled_at=cancelled_at,
        )

    def test_the_orchestrator_waits_for_the_judge(self) -> None:
        run = self._push()
        [orchestrator] = run.legs["ci-orchestrator"]
        self.assertGreaterEqual(orchestrator.start, run.ends[TAKE_OVER])
        self.assertEqual(orchestrator.inputs["part"], "same-tree")

    def test_a_judge_that_dies_as_a_whole_leaves_everything_to_main(self) -> None:
        for failing in ((TAKE_OVER,), (LOOK_UP, TAKE_OVER)):
            with self.subTest(failing=failing):
                [orchestrator] = self._push(*failing).legs["ci-orchestrator"]
                self.assertEqual(orchestrator.inputs["part"], "all")

    def test_the_take_over_speaks_for_a_look_up_that_died(self) -> None:
        self.assertIn(TAKE_OVER, self._push(LOOK_UP).legs)

    def test_the_orchestrator_still_needs_what_it_needed_before(self) -> None:
        for failing in ("run-policy", "detect-release", "resolve-priority"):
            with self.subTest(failing=failing):
                self.assertNotIn("ci-orchestrator", self._push(failing).legs)
        self.assertNotIn("ci-orchestrator", self._push(cancelled_at=1).legs)

    def test_a_judge_that_dies_as_a_whole_does_not_stop_a_release(self) -> None:
        for failing in ((), (LOOK_UP,), (TAKE_OVER,), (LOOK_UP, TAKE_OVER)):
            with self.subTest(failing=failing):
                run = self._push(*failing, said=RELEASE)
                self.assertEqual(run.results["release-version"], SUCCESS)

    def test_a_release_still_needs_what_it_needed_before(self) -> None:
        before = ("run-policy", "detect-release", "resolve-priority", "ci-orchestrator")
        for failing in (*before, "release-guard"):
            with self.subTest(failing=failing):
                run = self._push(failing, said=RELEASE, spoken=(failing,))
                self.assertNotIn("release-version", run.legs)
        self.assertNotIn("release-guard", self._push().legs)
        refused = self._push(said={**RELEASE, "release-guard": {"allowed": "false"}})
        self.assertNotIn("release-version", refused.legs)

    def test_a_cancelled_run_releases_nothing(self) -> None:
        whole = self._push(said=RELEASE)
        for job, following in (
            ("run-policy", "ci-orchestrator"),
            (TAKE_OVER, "ci-orchestrator"),
            ("ci-orchestrator", "release-guard"),
            ("release-guard", "release-version"),
        ):
            for minute in (whole.ends[job] - 1, whole.ends[job]):
                with self.subTest(job=job, minute=minute):
                    run = self._push(said=RELEASE, cancelled_at=minute)
                    self.assertNotIn(following, run.legs)
                    self.assertNotIn("release-version", run.legs)


class TestTheLastJob(unittest.TestCase):
    def test_a_pipeline_that_started_nothing_is_not_green(self) -> None:
        done = jobs_of("call-orchestrator.yml")["done"]
        [refuse] = [step for step in done["steps"] if "exit 1" in step["run"]]
        for selection, refused in (
            (SUCCESS, False),
            (SKIPPED, True),
            (FAILURE, True),
            (CANCELLED, True),
        ):
            with self.subTest(selection=selection):
                ends = dict.fromkeys(done["needs"], SKIPPED)
                ends["validate-selection"] = selection
                needs = {job: {"result": end} for job, end in ends.items()}
                asked = evaluate(refuse["if"], {"needs": needs})
                self.assertEqual(truthy(asked), refused)


class TestTheImageGroup(unittest.TestCase):
    def test_it_ends_green_without_a_build_when_the_images_were_taken_over(
        self,
    ) -> None:
        for build, skipped in ((True, set()), (False, {"build", "manifest"})):
            with self.subTest(build=build):
                run = play(
                    jobs_of("call-images-build-ci.yml"),
                    context={
                        "inputs": {"build": build},
                        "github": {"event_name": "push"},
                        "matrix": {"architecture": "amd64"},
                    },
                    outputs={},
                    outcome=lambda *_: (3, SUCCESS),
                )
                self.assertEqual(
                    {job for job, end in run.results.items() if end == SKIPPED}, skipped
                )
                self.assertEqual(run.results["pools"], SUCCESS)


if __name__ == "__main__":
    unittest.main()
