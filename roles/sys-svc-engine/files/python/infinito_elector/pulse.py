"""A sign that the election loop still goes round.

``python -m infinito_elector.pulse`` ends with 0 while it does. A loop that has
not begun, or has ended in good order, counts as one that does: an instance may
take hours to copy its data before the loop starts. Without the environment
variable ``ELECTOR_PULSE_FILE`` no sign is left.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

LOG = logging.getLogger("infinito_elector")
VARIABLE = "ELECTOR_PULSE_FILE"
FROZEN_SECONDS = 30
FIRST_PROCESS = "/proc/1/stat"
STARTED_FIELD = 19


def _place() -> Path | None:
    name = os.environ.get(VARIABLE)
    return Path(name) if name else None


def beat() -> None:
    """Say that the loop goes on. It runs in the main thread, and the threads that
    answer other instances say nothing: they go on beside a loop that hangs."""
    place = _place()
    if place is None or threading.current_thread() is not threading.main_thread():
        return
    new = place.with_suffix(".new")
    try:
        new.write_text(str(time.clock_gettime(time.CLOCK_BOOTTIME)))
        new.replace(place)
    except OSError as error:
        LOG.warning("cannot say that the election goes on: %s", error)


def rest() -> None:
    """Say that the loop has ended, because the engine may need long to end."""
    place = _place()
    if place is not None:
        place.unlink(missing_ok=True)


def container_started() -> float:
    """
    Returns:
        When the first process of this container began, as ``beat`` counts.
    """
    fields = Path(FIRST_PROCESS).read_text().rpartition(")")[2].split()
    return int(fields[STARTED_FIELD]) / os.sysconf("SC_CLK_TCK")


def goes_round() -> bool:
    """Whether nothing speaks against the loop. A sign of an earlier container of
    the same pod says nothing about this one."""
    place = _place()
    try:
        last = float(place.read_text()) if place else None
    except FileNotFoundError:
        last = None
    if last is None or last < container_started():
        return True
    return time.clock_gettime(time.CLOCK_BOOTTIME) - last < FROZEN_SECONDS


if __name__ == "__main__":
    sys.exit(0 if goes_round() else 1)
