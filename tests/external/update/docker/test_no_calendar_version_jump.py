"""Reject image bumps that move a semver pin onto a date-versioned line.

The updater ranks tags by their numeric parts, so a pin such as ``v1.0.6`` sorts
below ``v2026.9.24`` although an upstream that moved from dates to semver never
publishes on the date line again. The update job then proposes a downgrade in
disguise, every week.

This test asks the updater what it would bump today and fails for each bump
whose first component reads as a year while the pin's does not. Hold such a pin
to the release line it follows with ``follow: <tag>`` on the service in
``meta/services.yml``, see [follow.py](../../../../utils/update/follow.py), or
declare the move as deliberate with ``# nocheck: docker-version`` on the
``version:`` line.

Opt-in external test: it reads live third-party registries and runs only under
the external suite. An unreachable registry proposes no bump and so passes.
"""

from __future__ import annotations

import unittest

from utils.update import rolling
from utils.update.base import version_key
from utils.update.docker import find_outdated_updates

from . import PROJECT_ROOT

_FIRST_YEAR = 1000


def is_calendar_jump(current: str, latest: str) -> bool:
    """Whether *latest* leaves a non-date pin *current* for a date-versioned tag."""
    return version_key(current)[0] < _FIRST_YEAR <= version_key(latest)[0]


class TestCalendarJumpRule(unittest.TestCase):
    """The offline rule the live check applies."""

    def test_semver_to_date_is_a_jump(self) -> None:
        self.assertTrue(is_calendar_jump("v1.0.6", "v2026.9.24"))
        self.assertTrue(is_calendar_jump("1.2", "2026.7"))

    def test_ordinary_bumps_are_not_jumps(self) -> None:
        self.assertFalse(is_calendar_jump("v1.0.6", "v1.0.7"))
        self.assertFalse(is_calendar_jump("v1.0.6", "v2.0.0"))

    def test_a_date_pin_staying_on_dates_is_not_a_jump(self) -> None:
        self.assertFalse(is_calendar_jump("2026.7", "2026.8"))
        self.assertFalse(is_calendar_jump("2024.06", "2026.07"))


class TestNoCalendarVersionJump(unittest.TestCase):
    """No pin is proposed a move from semver onto dates."""

    def test_no_pin_moves_onto_a_date_versioned_line(self) -> None:
        offenders = [
            f"  {update.entry.role}/{update.entry.service}: "
            f"{update.entry.image} {update.entry.version} -> {update.latest}"
            for update in find_outdated_updates(PROJECT_ROOT, rolling.FIXED)
            if is_calendar_jump(update.entry.version, update.latest)
        ]

        if offenders:
            listing = "\n".join(sorted(offenders))
            self.fail(
                "The updater would move these pins onto a date-versioned line. "
                "Hold each to its release line with `follow: <tag>` on the "
                "service in meta/services.yml, or declare the move with "
                f"`# nocheck: docker-version`:\n{listing}"
            )


if __name__ == "__main__":
    unittest.main()
