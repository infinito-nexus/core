from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


def within(seconds: float, found: Callable[[], object]) -> object:
    """
    Args:
        seconds: how long to look.
        found: gives something true once it is there.

    Returns:
        What it gave, or its last answer.
    """
    end = time.monotonic() + seconds
    answer = found()
    while not answer and time.monotonic() < end:
        time.sleep(0.3)
        answer = found()
    return answer
