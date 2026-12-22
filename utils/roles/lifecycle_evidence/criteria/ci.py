from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.lifecycle_evidence.model import FAILED, MET, MISSING, Criterion

if TYPE_CHECKING:
    from utils.roles.lifecycle_evidence.model import CiRun, Outcome

SUCCESS = "success"


def counted(role: str, runs: list[CiRun], n: int) -> list[Outcome]:
    """Args:
        role: the role id.
        runs: deploy runs on upstream ``main``, newest first.
        n: how many runs that deployed the role count.

    Returns:
        The role's dedicated job outcomes in the newest *n* runs that deployed
        it, newest first; fewer when fewer runs deployed it.
    """
    return [run.outcomes[role] for run in runs if role in run.outcomes][:n]


def green(role: str, runs: list[CiRun], n: int) -> str:
    """Args:
        role: the role id.
        runs: deploy runs on upstream ``main``, newest first.
        n: how many runs that deployed the role count.

    Returns:
        :data:`MET` when all *n* counted jobs passed, :data:`FAILED` when one
        of them did not, :data:`MISSING` when fewer than *n* runs deployed it.
    """
    outcomes = counted(role, runs, n)
    if any(outcome.state != SUCCESS for outcome in outcomes):
        return FAILED
    return MET if len(outcomes) == n else MISSING


def dedicated_criterion(name: str, role: str, runs: list[CiRun], n: int) -> Criterion:
    """Args:
        name: the criterion name to report, ``deploy`` or ``full_cycle``.
        role: the role id.
        runs: deploy runs on upstream ``main``, newest first.
        n: how many consecutive runs that deployed the role must be green.

    Returns:
        The criterion, linking every counted job, the red ones when it fails.
    """
    outcomes = counted(role, runs, n)
    status = green(role, runs, n)
    red = tuple(o.url for o in outcomes if o.state != SUCCESS)
    if status == FAILED:
        detail = (
            f"dedicated deploy job not green in {len(red)} of the last "
            f"{len(outcomes)} runs on upstream main that deployed it"
        )
        return Criterion(name, status, detail, red)
    if status == MISSING:
        detail = (
            f"only {len(outcomes)} of the {n} required runs on upstream main "
            "deployed it"
        )
    else:
        detail = f"dedicated deploy job green in the last {n} runs on upstream main"
    return Criterion(name, status, detail, tuple(o.url for o in outcomes))
