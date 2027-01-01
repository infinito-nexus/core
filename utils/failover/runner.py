"""Run failover scenarios against a lab adapter and collect JUnit results."""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING, Protocol

from utils.failover.checker import (
    CheckerRun,
    audit,
    lost_window_s,
    max_write_gap_s,
    parse_checker_output,
)
from utils.failover.junit import CaseResult
from utils.failover.sampling import (
    Round,
    Sampler,
    answered,
    dual_writer_detail,
    dual_writer_windows,
    epoch_ms,
)
from utils.failover.scenarios import ELECTOR_ENGINES
from utils.failover.targets import Verdict, evaluate, evaluate_writer_overlap

if TYPE_CHECKING:
    from collections.abc import Callable

    from utils.failover.scenarios import Scenario

WARMUP_S = 10
FAULT_HOLD_S = 60
POLL_INTERVAL_S = 5
DUMP_TIMEOUT_S = 300


class Lab(Protocol):
    def prepare(self, injection: str) -> None:
        """Args: injection: the fault about to be injected."""

    def start_checker(self, run_id: str, duration_s: int) -> None:
        """Args: run_id: the run's id; duration_s: seconds the checker writes."""

    def checker_log(self) -> str:
        """Returns: the checker's output so far."""

    def stop_checker(self, run_id: str) -> None:
        """Args: run_id: the run whose checker stops."""

    def inject(self, injection: str) -> None:
        """Args: injection: the fault to inject."""

    def heal(self, injection: str) -> None:
        """Args: injection: the fault to heal."""

    def writer_round(self) -> Round:
        """Returns: one sample of which instances accept writes."""


def collect_checker(
    lab: Lab, *, timeout_s: int, sleep: Callable[[float], None] = time.sleep
) -> CheckerRun:
    """Poll the checker log until its audit dump is complete or time runs out.

    Args:
        lab: mode adapter.
        timeout_s: seconds of writing still ahead of the checker.
        sleep: injectable for tests.
    """
    log = ""
    for _ in range(max(1, (timeout_s + DUMP_TIMEOUT_S) // POLL_INTERVAL_S)):
        log = lab.checker_log()
        if parse_checker_output(log).done:
            break
        sleep(POLL_INTERVAL_S)
    return parse_checker_output(log)


def unfinished(run: CheckerRun) -> str:
    """Describe a checker run whose audit dump never completed.

    The write record tells an endpoint that stayed down (fails keep coming)
    apart from a checker that stopped writing (the record ends early).
    """
    events = list(run.acks.values()) + list(run.fails.values())
    detail = f"checker did not finish its audit dump ({len(run.acks)} acks, {len(run.fails)} fails"
    if run.started_ms is not None and events:
        last_ack = max(run.acks.values(), default=run.started_ms)
        detail += (
            f", last ack {(last_ack - run.started_ms) / 1000.0:.1f}s, "
            f"last write {(max(events) - run.started_ms) / 1000.0:.1f}s into the run"
        )
    return detail + ")"


def judge_run(engine: str, fault: str, run: CheckerRun) -> Verdict:
    """Judge one finished checker run's write gap and loss against the budget."""
    gap = max_write_gap_s(run)
    lost = audit(run)
    verdict = evaluate(
        engine,
        fault,
        gap_s=gap,
        lost=len(lost),
        lost_window_s=lost_window_s(run, lost),
    )
    verdict.notes.append(f"acks={len(run.acks)} fails={len(run.fails)} gap={gap:.1f}s")
    if lost and run.started_ms is not None:
        first, last = (
            (run.acks[seq] - run.started_ms) / 1000.0 for seq in (lost[0], lost[-1])
        )
        verdict.notes.append(
            f"lost seq {lost[0]}..{lost[-1]}, acknowledged {first:.1f}s..{last:.1f}s into the run"
        )
    return verdict


def _judge_writers(result: CaseResult, rounds: list[Round], injected_ms: int) -> None:
    """Judge the writer samples of one case.

    Args:
        result: case that gets the failures and notes.
        rounds: writer samples of the case.
        injected_ms: epoch ms since which the fault was in place.
    """
    overlap = evaluate_writer_overlap(dual_writer_windows(rounds))
    result.failures.extend(overlap.failures)
    result.notes.extend(overlap.notes)
    if overlap.failures:
        result.notes.append(dual_writer_detail(rounds))
    if not answered(rounds, after_ms=injected_ms, before_ms=math.inf, name=None):
        result.failures.append("no instance was sampled since the fault")


def run_plain(
    lab: Lab,
    engine: str,
    scenario: Scenario,
    *,
    duration_s: int,
    sleep: Callable[[float], None] = time.sleep,
    start_sampler: Callable[[Callable[[], Round]], Sampler] = lambda fn: Sampler(
        fn
    ).start(),
) -> CaseResult:
    """Run the plain flow: write, inject, hold, heal, audit.

    Writers are sampled during the fault on the elector engines, and two
    writers beyond the renew deadline fail the case.

    Args:
        lab: mode adapter.
        engine: engine under test.
        scenario: registry entry without a procedure.
        duration_s: seconds the checker writes.
        sleep: injectable for tests.
        start_sampler: injectable writer sampler.
    """
    run_id = f"{engine}-{scenario.name}-{int(time.time())}"
    started = time.monotonic()
    result = CaseResult(name=scenario.name)
    if scenario.injection:
        lab.prepare(scenario.injection)
    lab.start_checker(run_id, duration_s)
    sampler = None
    rounds: list[Round] | None = None
    injected_ms = 0
    try:
        if scenario.injection:
            if engine in ELECTOR_ENGINES:
                sampler = start_sampler(lab.writer_round)
            sleep(WARMUP_S)
            lab.inject(scenario.injection)
            injected_ms = epoch_ms()
            try:
                sleep(FAULT_HOLD_S)
            finally:
                lab.heal(scenario.injection)
        run = collect_checker(lab, timeout_s=duration_s, sleep=sleep)
    finally:
        if sampler is not None:
            rounds = sampler.stop()
        lab.stop_checker(run_id)

    if not run.done:
        result.failures.append(unfinished(run))
    else:
        verdict = judge_run(engine, scenario.fault, run)
        result.failures.extend(verdict.failures)
        result.notes.extend(verdict.notes)
    if rounds is not None:
        _judge_writers(result, rounds, injected_ms)
    result.seconds = time.monotonic() - started
    return result
