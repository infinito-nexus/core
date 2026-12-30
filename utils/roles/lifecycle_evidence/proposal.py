from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.roles.lifecycle_evidence.criteria.ci import dedicated_criterion, green
from utils.roles.lifecycle_evidence.criteria.cli import cli_criterion
from utils.roles.lifecycle_evidence.criteria.integrations import integration_criterion
from utils.roles.lifecycle_evidence.criteria.inventory import inventory_criterion
from utils.roles.lifecycle_evidence.criteria.playwright import playwright_criterion
from utils.roles.lifecycle_evidence.criteria.production import traffic_criterion
from utils.roles.lifecycle_evidence.criteria.readme import known_broken_criterion
from utils.roles.lifecycle_evidence.criteria.release import release_criterion
from utils.roles.lifecycle_evidence.criteria.review import review_criterion
from utils.roles.lifecycle_evidence.criteria.sso import sso_criterion
from utils.roles.lifecycle_evidence.model import (
    FAILED,
    MET,
    MISSING,
    WEB,
    Criterion,
    role_kind,
)

if TYPE_CHECKING:
    from pathlib import Path

    from utils.roles.lifecycle_evidence.model import CiRun, Sources

LADDER = ("alpha", "beta", "rc", "stable")
UNSET = "unset"


@dataclass(frozen=True)
class Context:
    """
    Attributes:
        roles_dir: the directory holding every role.
        sources: the external evidence.
        runs: the deploy runs on upstream ``main``, newest first.
        n: how many consecutive runs that deployed a role must be green.
        groups: the production inventory, group name to hosts.
        inventory: the production inventory path, as the report names it.
        domain: the production instance's ``DOMAIN_PRIMARY``.
        agents: logins of agent accounts.
        previous: role id to its verdict in the previous wave's plan; a role
            the previous plan leaves out has failed nothing there.
    """

    roles_dir: Path
    sources: Sources
    runs: list[CiRun]
    n: int
    groups: dict[str, set[str]]
    inventory: str
    domain: str
    agents: frozenset[str]
    previous: dict[str, Verdict]


@dataclass(frozen=True)
class Verdict:
    """
    Attributes:
        role: the role id.
        current: its ``lifecycle`` value, ``""`` when it has none.
        next: the ladder stage after *current*, ``None`` at ``stable`` or off
            the ladder.
        stages: every evaluated ladder stage to its criteria, in ladder order.
        proposed: the stage the wave moves the role to, ``None`` for no change.
        note: why the role stays where it is, or why it moves.
    """

    role: str
    current: str
    next: str | None
    stages: dict[str, list[Criterion]]
    proposed: str | None
    note: str


def _alpha(role: str, ctx: Context) -> list[Criterion]:
    role_dir = ctx.roles_dir / role
    surface = playwright_criterion if role_kind(role) == WEB else cli_criterion
    return [dedicated_criterion("deploy", role, ctx.runs, ctx.n), surface(role_dir)]


def _beta(role: str, ctx: Context) -> list[Criterion]:
    role_dir = ctx.roles_dir / role
    criteria = [
        integration_criterion(
            role_dir, ctx.roles_dir, lambda peer: green(peer, ctx.runs, ctx.n)
        ),
        known_broken_criterion(role_dir),
    ]
    if role_kind(role) == WEB:
        criteria.append(sso_criterion(role_dir))
    return criteria


def _rc(role: str, ctx: Context) -> list[Criterion]:
    web = role_kind(role) == WEB
    inventory = inventory_criterion(role, ctx.groups, ctx.inventory)
    cheap = [dedicated_criterion("full_cycle", role, ctx.runs, ctx.n), inventory]
    blocked = [c.name for c in cheap if c.status != MET]
    if blocked:
        reason = f"not checked while {', '.join(blocked)} is not met"
        traffic = FAILED if inventory.status == FAILED else MISSING
        probed = [Criterion("production-traffic", traffic, f"not probed: {reason}", ())]
        return [
            *cheap,
            *(probed if web else []),
            Criterion("review", MISSING, f"not read: {reason}", ()),
        ]
    probed = [traffic_criterion(ctx.roles_dir, role, ctx.domain, ctx.sources.probe)]
    return [
        *cheap,
        *(probed if web else []),
        review_criterion(ctx.sources.pull_requests(role), ctx.agents),
    ]


def _stable(role: str, ctx: Context) -> list[Criterion]:
    return [release_criterion(ctx.sources.release(role))]


STAGE_CRITERIA = {"alpha": _alpha, "beta": _beta, "rc": _rc, "stable": _stable}


def _failed(criteria: list[Criterion]) -> list[str]:
    return [c.name for c in criteria if c.status == FAILED]


def _repeated(stage: str, failed: list[str], previous: Verdict | None) -> list[str]:
    before = set(_failed(previous.stages.get(stage, []))) if previous else set()
    return [name for name in failed if name in before]


def _demotion(
    current: str,
    held: tuple[str, ...],
    stages: dict[str, list[Criterion]],
    previous: Verdict | None,
) -> tuple[str | None, str] | None:
    once: list[str] = []
    for stage in held:
        failed = _failed(stages[stage])
        twice = _repeated(stage, failed, previous)
        once.extend(name for name in failed if name not in twice)
        if not twice:
            continue
        target = LADDER[max(LADDER.index(stage) - 1, 0)]
        if target == current:
            return None, (
                f"{stage} fails on {', '.join(twice)} in two consecutive waves; "
                "the proposal never leaves the tested envelope"
            )
        return target, (
            f"{stage} no longer holds: {', '.join(twice)} failed in this and "
            "the previous wave"
        )
    if once:
        return None, (
            f"{', '.join(once)} failed in this wave only; a demotion needs the "
            "same criterion failed in the previous wave too"
        )
    return None


def _promotion(
    current: str,
    nxt: str | None,
    held: tuple[str, ...],
    stages: dict[str, list[Criterion]],
) -> tuple[str | None, str]:
    pending = [c.name for s in held for c in stages[s] if c.status != MET]
    if pending:
        return None, f"current stage not fully evidenced: {', '.join(pending)}"
    if nxt is None:
        return None, f"{current} is the top of the ladder"
    open_ = [c.name for c in stages[nxt] if c.status != MET]
    if open_:
        return None, f"{nxt} still needs {', '.join(open_)}"
    return nxt, f"{nxt} fully evidenced"


def _decide(
    current: str,
    nxt: str | None,
    stages: dict[str, list[Criterion]],
    previous: Verdict | None,
) -> tuple[str | None, str]:
    held = LADDER[: LADDER.index(current) + 1]
    demotion = _demotion(current, held, stages, previous)
    if demotion is not None:
        return demotion
    return _promotion(current, nxt, held, stages)


def evaluate(role: str, current: str, ctx: Context) -> Verdict:
    """
    Args:
        role: the role id.
        current: its ``lifecycle`` value, ``""`` when it has none.
        ctx: the evidence context.

    Returns:
        The verdict: a promotion by one stage when every criterion of every
        stage up to the next one is met; a demotion to the stage below the
        lowest held stage with a criterion that failed in this wave and in the
        previous one (never below ``alpha``); no change while evidence is only
        missing or a criterion failed in this wave alone.
    """
    if current not in LADDER:
        shown = current or UNSET
        return Verdict(role, current, None, {}, None, f"{shown} is off the ladder")
    index = LADDER.index(current)
    nxt = LADDER[index + 1] if index + 1 < len(LADDER) else None
    upto = LADDER[: LADDER.index(nxt) + 1] if nxt else LADDER
    stages = {stage: STAGE_CRITERIA[stage](role, ctx) for stage in upto}
    proposed, note = _decide(current, nxt, stages, ctx.previous.get(role))
    return Verdict(role, current, nxt, stages, proposed, note)
