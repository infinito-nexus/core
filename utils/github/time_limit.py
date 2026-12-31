"""Warn in the job summary when a job has used most of its time limit.

Args:
    workflow file name: the file of ``.github/workflows`` the job is in.
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

from utils.annotations.message import warning
from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
SHARE = 0.7


def limit_minutes(workflow: str, job: str) -> int:
    """
    Args:
        workflow: the text of a workflow file.
        job: the id of one of its jobs.

    Returns:
        The ``timeout-minutes`` of the job itself, not that of a step.
    """
    _, _, jobs = workflow.partition("\njobs:\n")
    block = re.search(
        rf"^  {re.escape(job)}:\n(?:(?: {{3,}}.*)?\n)*?    timeout-minutes: (\d+)$",
        jobs,
        re.MULTILINE,
    )
    if block is None:
        raise ValueError(f"the job {job!r} has no timeout-minutes")
    return int(block[1])


def verdict(job: str, minutes: float, limit: int) -> str | None:
    """
    Args:
        job: the id of the job.
        minutes: how long the job has run.
        limit: its time limit in minutes.

    Returns:
        The warning, or ``None`` while the job stays within ``SHARE``.
    """
    if minutes <= SHARE * limit:
        return None
    return (
        f"The job {job} has used {minutes:.0f} of its {limit} minutes "
        f"({minutes / limit:.0%}). GitHub stops it at the limit: make it faster "
        "or split its work before that happens."
    )


def main() -> None:
    job = os.environ["GITHUB_JOB"]
    began = Path(os.environ["GITHUB_EVENT_PATH"]).parent.stat().st_mtime
    text = read_text(str(WORKFLOWS / sys.argv[1]))
    message = verdict(job, (time.time() - began) / 60, limit_minutes(text, job))
    if message is None:
        return
    warning(message, title="Time limit")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        summary.write(f"> [!WARNING]\n> {message}\n\n")


if __name__ == "__main__":
    main()
