from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.lifecycle_evidence.model import MET
from utils.roles.lifecycle_evidence.proposal import UNSET

if TYPE_CHECKING:
    from utils.roles.lifecycle_evidence.model import Criterion
    from utils.roles.lifecycle_evidence.proposal import Verdict


def _label(value: str | None, empty: str) -> str:
    return value or empty


def _head(verdict: Verdict) -> str:
    return (
        f"{verdict.role}: current {_label(verdict.current, UNSET)}, "
        f"next {_label(verdict.next, '-')}, "
        f"proposal {_label(verdict.proposed, 'none')} ({verdict.note})"
    )


def _criterion_lines(criterion: Criterion) -> list[str]:
    return [
        f"    [{criterion.status}] {criterion.name}: {criterion.detail}",
        *(f"      {link}" for link in criterion.links),
    ]


def render(verdict: Verdict) -> str:
    """Args:
        verdict: one role's verdict.

    Returns:
        Its report block: current stage, next stage, proposal, every criterion
        of the next stage, and every unmet criterion of the stages below.
    """
    lines = [_head(verdict)]
    for stage, criteria in verdict.stages.items():
        shown = [c for c in criteria if stage == verdict.next or c.status != MET]
        if shown:
            lines.append(f"  {stage}:")
            lines.extend(line for c in shown for line in _criterion_lines(c))
    return "\n".join(lines)
