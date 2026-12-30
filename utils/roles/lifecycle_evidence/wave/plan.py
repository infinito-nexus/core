from __future__ import annotations

from utils.roles.lifecycle_evidence.model import Criterion
from utils.roles.lifecycle_evidence.proposal import Verdict


def verdict_to_dict(verdict: Verdict) -> dict:
    """Args:
        verdict: one role's verdict.

    Returns:
        Its JSON-ready form, the shape :func:`verdict_from_dict` reads.
    """
    return {
        "role": verdict.role,
        "current": verdict.current,
        "next": verdict.next,
        "proposed": verdict.proposed,
        "note": verdict.note,
        "stages": {
            stage: [
                {
                    "name": c.name,
                    "status": c.status,
                    "detail": c.detail,
                    "links": list(c.links),
                }
                for c in criteria
            ]
            for stage, criteria in verdict.stages.items()
        },
    }


def verdict_from_dict(raw: dict) -> Verdict:
    """Args:
        raw: one entry of a plan's ``verdicts`` list.

    Returns:
        The verdict it records.
    """
    return Verdict(
        raw["role"],
        raw["current"],
        raw["next"],
        {
            stage: [
                Criterion(c["name"], c["status"], c["detail"], tuple(c["links"]))
                for c in criteria
            ]
            for stage, criteria in raw["stages"].items()
        },
        raw["proposed"],
        raw["note"],
    )


def plan_to_dict(verdicts: list[Verdict], runs: int) -> dict:
    """Args:
        verdicts: every evaluated role's verdict.
        runs: the N the CI criteria counted.

    Returns:
        The plan the wave writer reads.
    """
    return {"runs": runs, "verdicts": [verdict_to_dict(v) for v in verdicts]}


def by_role(plan: dict) -> dict[str, Verdict]:
    """
    Args:
        plan: a plan as :func:`plan_to_dict` builds it.

    Returns:
        Role id to its recorded verdict.
    """
    return {raw["role"]: verdict_from_dict(raw) for raw in plan["verdicts"]}


def changes(plan: dict) -> list[Verdict]:
    """Args:
        plan: a plan as :func:`plan_to_dict` builds it.

    Returns:
        The verdicts that move their role, in plan order.
    """
    verdicts = [verdict_from_dict(raw) for raw in plan["verdicts"]]
    return [v for v in verdicts if v.proposed is not None]
