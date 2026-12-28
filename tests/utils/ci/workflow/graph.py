from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from tests.utils.ci.workflow.expression import (
    STATUS_FUNCTIONS,
    evaluate,
    render,
    truthy,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    Outcome = Callable[[str, Mapping[str, Any], Mapping[str, Any]], tuple[float, str]]

SUCCESS = "success"
FAILURE = "failure"
CANCELLED = "cancelled"
SKIPPED = "skipped"

_STATUS_CALL = re.compile(rf"\b({'|'.join(STATUS_FUNCTIONS)})\(")


@dataclass(frozen=True)
class Leg:
    """One started job, or one row of a started matrix.

    Args:
        job: id of the job in the workflow.
        name: its rendered display name.
        inputs: its rendered ``with`` block.
        start: minute it starts at.
        end: minute it ends at.
        result: how it ends.
    """

    job: str
    name: str
    inputs: Mapping[str, Any]
    start: float
    end: float
    result: str


@dataclass
class Played:
    """The run :func:`play` returns.

    Args:
        legs: every leg that started, by job id; a skipped job has none.
        results: the result of every job.
        ends: the minute every job was finished or skipped.
    """

    legs: dict[str, list[Leg]] = field(default_factory=dict)
    results: dict[str, str] = field(default_factory=dict)
    ends: dict[str, float] = field(default_factory=dict)


def _needs(job: Mapping[str, Any]) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def _ancestors(jobs: Mapping[str, Any], name: str) -> set[str]:
    direct = _needs(jobs[name])
    return set(direct).union(*(_ancestors(jobs, need) for need in direct))


def _ordered(jobs: Mapping[str, Any]) -> list[str]:
    return sorted(jobs, key=lambda name: len(_ancestors(jobs, name)))


def _rendered(value: Any, context: Mapping[str, Any]) -> Any:
    if not isinstance(value, str):
        return value
    whole = re.fullmatch(r"\$\{\{((?:(?!\}\}).)*)\}\}", value.strip(), re.DOTALL)
    return evaluate(whole[1], context) if whole else render(value, context)


def _rows(job: Mapping[str, Any], context: Mapping[str, Any]) -> list[dict[str, Any]]:
    matrix = (job.get("strategy") or {}).get("matrix") or {}
    if "include" not in matrix:
        return [{}]
    include = matrix["include"]
    rows = evaluate(include, context) if isinstance(include, str) else include
    if not rows:
        raise ValueError(f"GitHub refuses a matrix without a row: {include}")
    return rows


def _overall(legs: list[Leg]) -> str:
    results = {leg.result for leg in legs}
    return next((bad for bad in (FAILURE, CANCELLED) if bad in results), SUCCESS)


def _stopped(legs: list[Leg], minute: float) -> list[Leg]:
    return [
        replace(leg, end=max(minute, leg.start), result=CANCELLED)
        if leg.end > minute
        else leg
        for leg in legs
    ]


def _status(before: set[str], *, cancelled: bool) -> dict[str, Callable[[], bool]]:
    return {
        "always": lambda: True,
        "cancelled": lambda: cancelled,
        "failure": lambda: FAILURE in before,
        "success": lambda: before <= {SUCCESS} and not cancelled,
    }


def _allowed(
    condition: str, seen: Mapping[str, Any], status: Mapping[str, Callable[[], bool]]
) -> bool:
    asked = truthy(evaluate(condition, seen, status))
    return asked and (bool(_STATUS_CALL.search(condition)) or status["success"]())


def _legs(
    name: str,
    job: Mapping[str, Any],
    seen: Mapping[str, Any],
    start: float,
    outcome: Outcome,
) -> list[Leg]:
    legs = []
    for row in _rows(job, seen):
        inside = {**seen, "matrix": row}
        inputs = {
            key: _rendered(value, inside)
            for key, value in (job.get("with") or {}).items()
        }
        minutes, result = outcome(name, inputs, inside)
        title = render(str(job.get("name", name)), inside)
        legs.append(Leg(name, title, inputs, start, start + minutes, result))
    broken = [leg.end for leg in legs if leg.result == FAILURE]
    if broken and (job.get("strategy") or {}).get("fail-fast", True):
        return _stopped(legs, min(broken))
    return legs


def play(
    jobs: Mapping[str, Any],
    *,
    context: Mapping[str, Any],
    outputs: Mapping[str, Mapping[str, str]],
    outcome: Outcome,
    cancelled_at: float | None = None,
) -> Played:
    """
    Args:
        jobs: the ``jobs`` of the parsed workflow.
        context: the contexts the run starts with (``inputs``, ``github``,
            ``vars``).
        outputs: the outputs of the jobs that have some.
        outcome: called with a leg's job id, its rendered ``with`` block and
            the contexts it sees; returns its minutes and its result.
        cancelled_at: the minute somebody cancels the run.

    Returns:
        The legs, results and end of every job.

    Raises:
        ValueError: an expression GitHub cannot read, or a started matrix
            without a row.
    """
    run = Played()
    for name in _ordered(jobs):
        job = jobs[name]
        needs = _needs(job)
        start = max((run.ends[need] for need in needs), default=0.0)
        cancelled = cancelled_at is not None and start >= cancelled_at
        before = {run.results[other] for other in _ancestors(jobs, name)}
        seen = {
            **context,
            "needs": {
                need: {"result": run.results[need], "outputs": outputs.get(need, {})}
                for need in needs
            },
        }
        condition = str(job.get("if", "success()"))
        if not _allowed(condition, seen, _status(before, cancelled=cancelled)):
            run.results[name] = SKIPPED
            run.ends[name] = start
            continue
        legs = _legs(name, job, seen, start, outcome)
        if cancelled_at is not None and not cancelled:
            legs = _stopped(legs, cancelled_at)
        run.legs[name] = legs
        run.results[name] = _overall(legs)
        run.ends[name] = max(leg.end for leg in legs)
    return run
