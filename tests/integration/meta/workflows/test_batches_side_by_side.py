# covers: .github/workflows/call-orchestrator.yml cli/meta/ci/beside.py default.env
from __future__ import annotations

import json
import unittest
from typing import TYPE_CHECKING, Any

from cli.meta.ci import beside, slots
from tests.utils.ci.workflow.expression import evaluate, truthy
from tests.utils.ci.workflow.graph import (
    CANCELLED,
    FAILURE,
    SKIPPED,
    SUCCESS,
    Leg,
    Played,
    play,
)
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Mapping

WORKFLOW = PROJECT_ROOT / ".github/workflows/call-orchestrator.yml"
DEPLOY = "./.github/workflows/call-test-deploy.yml"
SELECTION = "validate-selection"
WORKSPACE = "test-workspace"
CONSUMED = (SELECTION, "images-mirror-missing", "vulnerability-db")
CHECKS = ("lint", "test")
IMAGES = "build-ci-images"
PLACES = 434
MINUTES = {
    "lint": 25,
    "test": 36,
    IMAGES: 26,
    WORKSPACE: 116,
    "batch 0": 200,
    "batch 1": 270,
    "test-runner-smoke": 9,
}
OTHER_MINUTES = 3
OPEN = {"chunk_gate": False}


class Batches(unittest.TestCase):
    def setUp(self) -> None:
        workflow = load_yaml_any(str(WORKFLOW))
        triggers = workflow.get("on") or workflow[True]
        declared = triggers["workflow_call"]["inputs"]
        self.jobs = workflow["jobs"]
        self.defaults = {name: body["default"] for name, body in declared.items()}
        self.blocks = slots.chunk_blocks()

    def play(
        self,
        *,
        rows: int = 272,
        starred: int = 1,
        failing: tuple[str, ...] = (),
        cancelled_at: float | None = None,
        planner_answers: bool = True,
        **inputs: Any,
    ) -> Played:
        context = {
            "inputs": {**self.defaults, **inputs},
            "github": {"run_number": 7, "ref": "refs/heads/main", "sha": "0" * 40},
            "vars": {"CI_SELF_HOSTED_RUNNER_COUNT": "1"},
        }
        asked = self.asks(context["inputs"])
        first = evaluate(self.jobs[SELECTION]["with"]["resume_from_chunk"], context)
        named = beside.batches(
            rows,
            places=PLACES,
            blocks=self.blocks,
            first=int(first),
            starred=starred,
        )

        def outcome(
            job: str, given: Mapping[str, Any], seen: Mapping[str, Any]
        ) -> tuple[float, str]:
            batch = self.jobs[job].get("uses") == DEPLOY
            key = f"batch {given['index']}" if batch else job
            refused = any(
                "exit 1" in step.get("run", "")
                and truthy(evaluate(step["if"], seen, {}))
                for step in self.jobs[job].get("steps", [])
            )
            bad = refused or key in failing
            return MINUTES.get(key, OTHER_MINUTES), FAILURE if bad else SUCCESS

        return play(
            self.jobs,
            context=context,
            outputs={
                SELECTION: {
                    "starred": str(starred),
                    "beside": json.dumps(named) if asked and planner_answers else "",
                }
            },
            outcome=outcome,
            cancelled_at=cancelled_at,
        )

    def asks(self, inputs: Mapping[str, Any]) -> bool:
        wanted = self.jobs[SELECTION]["with"]["beside"]
        return truthy(evaluate(str(wanted), {"inputs": inputs}))

    def batches(self, run: Played) -> dict[str, Leg]:
        legs = [
            leg
            for job, started in run.legs.items()
            if self.jobs[job].get("uses") == DEPLOY
            for leg in started
        ]
        found = {leg.inputs["index"]: leg for leg in legs}
        self.assertEqual(len(found), len(legs), "a batch must deploy once")
        return found

    def indices(self, first: int = 0) -> list[str]:
        return [str(index) for index in range(first, self.blocks)]

    def assert_one_after_the_other(self, found: Mapping[str, Leg]) -> None:
        for index in range(1, self.blocks):
            with self.subTest(batch=index):
                self.assertGreaterEqual(
                    found[str(index)].start, found[str(index - 1)].end
                )


class TestWithoutTheGate(Batches):
    def test_every_batch_starts_together_with_batch_0(self) -> None:
        run = self.play(**OPEN)
        found = self.batches(run)
        self.assertEqual(sorted(found), self.indices())
        self.assertEqual(len({leg.start for leg in found.values()}), 1)
        self.assertLess(found["1"].start, run.ends[WORKSPACE])

    def test_the_run_lasts_as_long_as_its_longest_batch(self) -> None:
        together = self.play(**OPEN)
        in_line = self.play(rows=PLACES + 1, **OPEN)
        begun = self.batches(together)["0"].start
        self.assertEqual(together.ends["done"], begun + 270 + OTHER_MINUTES)
        self.assertEqual(
            in_line.ends["done"] - together.ends["done"],
            200 + (self.blocks - 2) * OTHER_MINUTES,
        )

    def test_rows_that_do_not_fit_keep_the_batches_in_line(self) -> None:
        found = self.batches(self.play(rows=PLACES + 1, **OPEN))
        self.assertEqual(sorted(found), self.indices())
        self.assert_one_after_the_other(found)

    def test_a_batch_deploys_the_same_either_way(self) -> None:
        together = self.batches(self.play(starred=2, **OPEN))
        in_line = self.batches(self.play(rows=PLACES + 1, starred=2, **OPEN))
        self.assertEqual(sorted(together), sorted(in_line))
        for index, leg in together.items():
            with self.subTest(batch=index):
                self.assertEqual(leg.inputs, in_line[index].inputs)
                self.assertEqual(leg.name, in_line[index].name)

    def test_a_red_batch_stops_no_other_and_fails_the_run(self) -> None:
        for rows in (272, PLACES + 1):
            for red in ("0", "2"):
                with self.subTest(rows=rows, red=red):
                    run = self.play(rows=rows, failing=(f"batch {red}",), **OPEN)
                    results = {i: leg.result for i, leg in self.batches(run).items()}
                    self.assertEqual(results.pop(red), FAILURE)
                    self.assertEqual(set(results.values()), {SUCCESS})
                    self.assertEqual(len(results), self.blocks - 1)
                    self.assertEqual(run.results["done"], FAILURE)

    def test_a_planner_that_named_nothing_stops_the_run_loudly(self) -> None:
        with self.assertRaises(ValueError):
            self.play(planner_answers=False, **OPEN)

    def test_a_fast_run_or_one_without_deploys_starts_no_batch(self) -> None:
        for inputs in ({"part": "fast"}, {"deploy": False}):
            with self.subTest(inputs=inputs):
                run = self.play(**OPEN, **inputs)
                self.assertEqual(self.batches(run), {})
                self.assertEqual(run.results["done"], SUCCESS)

    def test_only_a_run_that_can_start_them_together_plans_it(self) -> None:
        for inputs, asks in (
            ({}, False),
            (OPEN, True),
            ({**OPEN, "part": "deploy"}, True),
            ({**OPEN, "part": "fast"}, False),
            ({**OPEN, "deploy": False}, False),
        ):
            with self.subTest(inputs=inputs):
                self.assertIs(self.asks({**self.defaults, **inputs}), asks)

    def test_the_deploy_part_starts_together_without_lint_and_tests(self) -> None:
        run = self.play(part="deploy", **OPEN)
        self.assertEqual(run.results["lint"], SKIPPED)
        found = self.batches(run)
        self.assertEqual(sorted(found), self.indices())
        self.assertEqual({leg.start for leg in found.values()}, {6.0})


class TestWithTheGate(Batches):
    def test_the_batches_start_one_after_the_other(self) -> None:
        run = self.play()
        found = self.batches(run)
        self.assertEqual(sorted(found), self.indices())
        self.assertNotIn("test-deploy-chunk-beside", run.legs)
        self.assert_one_after_the_other(found)

    def test_a_red_batch_0_or_workspace_test_stops_the_later_batches(self) -> None:
        for red in ("batch 0", WORKSPACE):
            with self.subTest(red=red):
                run = self.play(failing=(red,))
                self.assertEqual(sorted(self.batches(run)), ["0"])
                self.assertEqual(run.results["done"], FAILURE)

    def test_a_red_batch_in_the_middle_stops_the_later_batches(self) -> None:
        run = self.play(failing=("batch 2",))
        self.assertEqual(sorted(self.batches(run)), ["0", "1", "2"])
        self.assertEqual(run.results["done"], FAILURE)


class TestEitherWay(Batches):
    def test_a_resumed_run_deploys_every_batch_from_its_start(self) -> None:
        for gate in (True, False):
            for first in range(self.blocks + 1):
                with self.subTest(gate=gate, first=first):
                    run = self.play(chunk_gate=gate, resume_from_chunk=str(first))
                    self.assertEqual(sorted(self.batches(run)), self.indices(first))
                    self.assertEqual(run.results["done"], SUCCESS)

    def test_the_first_batches_wait_for_no_check_and_no_image(self) -> None:
        for gate, first in ((True, ["0"]), (False, self.indices())):
            with self.subTest(gate=gate):
                run = self.play(chunk_gate=gate)
                found = self.batches(run)
                ready = max(run.ends[job] for job in CONSUMED)
                for index in first:
                    self.assertEqual(found[index].start, ready)
                for job in (*CHECKS, IMAGES):
                    self.assertLess(ready, run.ends[job])

    def test_a_red_check_or_image_keeps_the_run_red(self) -> None:
        for gate in (True, False):
            for red in (*CHECKS, IMAGES):
                with self.subTest(gate=gate, red=red):
                    run = self.play(chunk_gate=gate, failing=(red,))
                    self.assertEqual(self.batches(run)["0"].result, SUCCESS)
                    self.assertEqual(run.results["done"], FAILURE)

    def test_a_red_check_stops_every_batch_still_in_line(self) -> None:
        for inputs in ({}, {**OPEN, "rows": PLACES + 1}):
            for red in CHECKS:
                with self.subTest(inputs=inputs, red=red):
                    run = self.play(failing=(red,), **inputs)
                    self.assertEqual(sorted(self.batches(run)), ["0"])

    def test_a_red_image_leaves_the_batches_in_line_to_their_rows(self) -> None:
        run = self.play(rows=PLACES + 1, failing=(IMAGES,), **OPEN)
        self.assertEqual(sorted(self.batches(run)), self.indices())

    def test_no_batch_starts_without_what_its_rows_consume(self) -> None:
        for gate in (True, False):
            for red in CONSUMED:
                with self.subTest(gate=gate, red=red):
                    run = self.play(chunk_gate=gate, failing=(red,))
                    self.assertEqual(self.batches(run), {})
                    self.assertEqual(run.results["done"], FAILURE)

    def test_a_cancelled_run_starts_nothing_more_and_ends_red(self) -> None:
        for gate in (True, False):
            with self.subTest(gate=gate):
                early = self.play(chunk_gate=gate, cancelled_at=5)
                self.assertEqual(self.batches(early), {})
                self.assertEqual(early.results["done"], FAILURE)
                late = self.play(chunk_gate=gate, cancelled_at=100)
                running = self.batches(late)
                self.assertEqual(running["0"].result, CANCELLED)
                self.assertEqual(max(leg.end for leg in running.values()), 100)
                self.assertEqual(late.results["done"], FAILURE)

    def test_the_failure_report_waits_for_every_batch(self) -> None:
        for gate in (True, False):
            with self.subTest(gate=gate):
                run = self.play(chunk_gate=gate)
                [report] = run.legs["report-main-failures"]
                self.assertGreaterEqual(
                    report.start, max(leg.end for leg in self.batches(run).values())
                )

    def test_the_runner_check_follows_batch_0_alone(self) -> None:
        for gate in (True, False):
            with self.subTest(gate=gate):
                run = self.play(chunk_gate=gate)
                [smoke] = run.legs["test-runner-smoke"]
                self.assertEqual(smoke.start, self.batches(run)["0"].end)


if __name__ == "__main__":
    unittest.main()
