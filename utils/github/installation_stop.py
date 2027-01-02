from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

STOP_STEP = "🛑 End here when the run is already red"
WAIT_STEP = "⏳ Wait for the image of this installation"
NOT_RUN = "cancelled"


def conclusion(job: Mapping) -> str | None:
    """
    Args:
        job: one job of a run's job list, with its ``steps``.

    Returns:
        How the job ended; ``cancelled`` for one a stop mark ended or
        whose image never came.
    """
    stopped = any(
        step.get("name") in (STOP_STEP, WAIT_STEP)
        and step.get("conclusion") == "failure"
        for step in job.get("steps") or ()
    )
    return NOT_RUN if stopped else job.get("conclusion")
