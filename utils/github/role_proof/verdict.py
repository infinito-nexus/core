from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.github.role_proof.model import (
    FAILED,
    PARTIAL,
    PASSED,
    SKIPPED,
    UNREADABLE,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from utils.github.role_proof.model import BrowserRun, Proof, RoleProof
    from utils.github.variant.label import Label

COVERED = "covered"
UNTESTED = "untested"
NOT_RUN = "not run"
GREEN = "success"
_UNPROVEN = (PARTIAL, SKIPPED, UNREADABLE)


@dataclass(frozen=True)
class Installation:
    """One deploy row of the run.

    Args:
        job_id: the job that ran it.
        conclusion: how GitHub says the job ended.
        label: what the title of the job says about the row, None when it says
            nothing readable.
        role: the role the title names, None when the default branch knows no
            role of that name.
        proof: its result file, None when it left no valid one.
    """

    job_id: int
    conclusion: str | None
    label: Label | None
    role: str | None
    proof: Proof | None

    @property
    def failed_test(self) -> bool:
        return self.proof is not None and any(
            outcome(entry) == FAILED for entry in self.proof.roles
        )

    @property
    def green(self) -> bool:
        return (
            self.conclusion == GREEN and self.proof is not None and not self.failed_test
        )


@dataclass(frozen=True)
class RoleVerdict:
    """
    Args:
        role: the touched role.
        state: ``PASSED`` or ``COVERED``, else why the role is missing:
            ``FAILED``, ``PARTIAL``, ``SKIPPED``, ``UNREADABLE``, ``UNTESTED``
            or ``NOT_RUN``.
        runs: the rows that ran it, each with what it recorded. Those that
            decided the state come first, the green ones before the others.
    """

    role: str
    state: str
    runs: tuple[tuple[Installation, RoleProof], ...]

    @property
    def missing(self) -> bool:
        return self.state not in (PASSED, COVERED)


@dataclass(frozen=True)
class Report:
    """
    Args:
        commit: the commit the rows deployed.
        roles: one verdict per touched role, the missing ones first.
        removed: the touched roles the commit no longer holds.
        installations: every deploy row of the run.
        complete: whether GitHub listed every changed file.
    """

    commit: str
    roles: tuple[RoleVerdict, ...]
    removed: tuple[str, ...]
    installations: tuple[Installation, ...]
    complete: bool

    @property
    def missing(self) -> int:
        return sum(verdict.missing for verdict in self.roles)

    @property
    def not_green(self) -> tuple[Installation, ...]:
        return tuple(row for row in self.installations if not row.green)

    @property
    def proven(self) -> bool:
        return (
            self.complete
            and bool(self.installations)
            and not self.missing
            and not self.not_green
        )


def verdicts(
    roles: Iterable[str],
    installations: Sequence[Installation],
    needs_own_test: Callable[[str], bool],
) -> tuple[RoleVerdict, ...]:
    """
    Args:
        roles: the touched roles.
        installations: every deploy row of the run.
        needs_own_test: whether a row that merely ran the role is no proof.

    Returns:
        one verdict per role, the missing ones first, each group by name.
    """
    found = []
    for role in roles:
        runs = [
            (row, entry)
            for row in installations
            if row.proof is not None
            for entry in row.proof.roles
            if entry.role == role
        ]
        state = _state([outcome(entry) for _, entry in runs])
        runs.sort(key=lambda run: (outcome(run[1]) != state, not run[0].green))
        if state not in (PASSED, FAILED, NOT_RUN) and not needs_own_test(role):
            state = COVERED
        found.append(RoleVerdict(role, state, tuple(runs)))
    return tuple(sorted(found, key=lambda entry: (not entry.missing, entry.role)))


def _state(outcomes: Sequence[str]) -> str:
    ranked = (PASSED, FAILED, *_UNPROVEN, UNTESTED)
    return next((state for state in ranked if state in outcomes), NOT_RUN)


def outcome(entry: RoleProof) -> str:
    """What one row says about one role. A single failed test outweighs the rest."""
    results = {_browser_result(run) for run in entry.browser}
    results |= {run.result for run in entry.cli}
    ranked = (FAILED, PASSED, *_UNPROVEN)
    return next((state for state in ranked if state in results), UNTESTED)


def _browser_result(run: BrowserRun) -> str:
    """A killed run can also leave no report at all; then only its job is red."""
    if run.counts is None or run.counts.failed:
        return FAILED
    return PASSED if run.counts.passed or run.counts.flaky else SKIPPED
