"""Recognise a run that a newer run superseded: a cancellation triggered by a
label event or a newer push, shown as a red "Finish pipeline" step or, on a
draft, a red "Finish fast tests" step, is not a failure. The routine waits for
the superseding run instead of triaging it.
"""

from __future__ import annotations

import re

_SUPERSEDE = re.compile(
    r"higher priority waiting request"
    r"|superseded by (?:a )?newer"
    r"|cancel(?:l)?ed by a newer",
    re.IGNORECASE,
)

_FINISH = re.compile(r"finish (?:pipeline|fast tests)", re.IGNORECASE)

_RED = re.compile(
    r"✗|✘|×|##\[error\]|cancel(?:l)?ed|failed|failure",
    re.IGNORECASE,
)


def is_superseded(log: str) -> bool:
    """Return whether ``log`` is a run cancelled by a superseding run.

    True when the log both carries a supersession signal (a newer run took the
    concurrency slot) and shows the finish step red; a red finish step
    without that signal is a genuine failure, not a superseded run.

    Args:
        log: the captured run log.
    """
    if not _SUPERSEDE.search(log):
        return False
    return any(_FINISH.search(line) and _RED.search(line) for line in log.splitlines())
