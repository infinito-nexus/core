# covers: tests/utils/ci/workflow/expression.py tests/utils/ci/workflow/graph.py
from __future__ import annotations

import unittest
from typing import TYPE_CHECKING, Any

from tests.utils.ci.workflow.graph import (
    CANCELLED,
    FAILURE,
    SKIPPED,
    SUCCESS,
    Played,
    play,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

JOBS = {
    "last": {"needs": ["wide", "late"], "if": "${{ always() }}"},
    "first": {},
    "wide": {
        "needs": "first",
        "name": "Part ${{ matrix.part }}",
        "strategy": {
            "matrix": {"include": "${{ fromJSON(needs.first.outputs.rows) }}"}
        },
        "with": {"part": "${{ matrix.part }}", "fixed": True},
    },
    "late": {"needs": "wide", "if": "${{ inputs.late }}"},
}
MINUTES = {"first": 5, "a": 10, "b": 30, "late": 7, "last": 1}


def _play(
    jobs: Mapping[str, Any] = JOBS,
    *,
    failing: tuple[str, ...] = (),
    rows: str = '[{"part": "a"}, {"part": "b"}]',
    cancelled_at: float | None = None,
) -> Played:
    def outcome(job: str, inputs: Mapping[str, Any], _: object) -> tuple[float, str]:
        key = inputs.get("part", job)
        return MINUTES[key], FAILURE if key in failing else SUCCESS

    return play(
        jobs,
        context={"inputs": {"late": True}},
        outputs={"first": {"rows": rows}},
        outcome=outcome,
        cancelled_at=cancelled_at,
    )


class TestPlay(unittest.TestCase):
    def test_a_job_starts_when_its_last_need_has_ended(self) -> None:
        run = _play()
        self.assertEqual(run.ends, {"first": 5, "wide": 35, "late": 42, "last": 43})
        self.assertEqual(set(run.results.values()), {SUCCESS})

    def test_a_matrix_opens_one_leg_per_row(self) -> None:
        legs = _play().legs["wide"]
        self.assertEqual([leg.name for leg in legs], ["Part a", "Part b"])
        self.assertEqual([leg.start for leg in legs], [5, 5])
        self.assertEqual(legs[1].inputs, {"part": "b", "fixed": True})

    def test_a_started_matrix_without_a_row_raises(self) -> None:
        with self.assertRaises(ValueError):
            _play(rows="[]")

    def test_a_condition_without_a_status_call_needs_every_ancestor_green(self) -> None:
        run = _play(failing=("first",))
        self.assertEqual(run.results["wide"], SKIPPED)
        self.assertEqual(run.results["late"], SKIPPED)
        self.assertEqual(run.results["last"], SUCCESS)

    def test_a_red_row_stops_its_matrix_unless_fail_fast_is_off(self) -> None:
        run = _play(failing=("a",))
        self.assertEqual([leg.result for leg in run.legs["wide"]], [FAILURE, CANCELLED])
        self.assertEqual(run.ends["wide"], 15)
        strategy = {**JOBS["wide"]["strategy"], "fail-fast": False}
        jobs = {**JOBS, "wide": {**JOBS["wide"], "strategy": strategy}}
        run = _play(jobs, failing=("a",))
        self.assertEqual([leg.result for leg in run.legs["wide"]], [FAILURE, SUCCESS])
        self.assertEqual((run.ends["wide"], run.results["wide"]), (35, FAILURE))

    def test_a_cancel_stops_what_runs_and_what_has_not_started(self) -> None:
        run = _play(cancelled_at=20)
        self.assertEqual([leg.result for leg in run.legs["wide"]], [SUCCESS, CANCELLED])
        self.assertEqual(run.ends["wide"], 20)
        self.assertEqual(run.results["late"], SKIPPED)
        self.assertEqual(run.results["last"], SUCCESS)


if __name__ == "__main__":
    unittest.main()
