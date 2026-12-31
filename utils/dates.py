from __future__ import annotations

import contextlib
import datetime as dt


def iso_day(value: object) -> dt.date:
    """
    Args:
        value: a day as YAML yields it, a date or a ``YYYY-MM-DD`` text.

    Returns:
        The day.

    Raises:
        ValueError: *value* is absent, a timestamp or no such day; the message
            reads on from the name of the key.
    """
    if type(value) is dt.date:
        return value
    if isinstance(value, str):
        with contextlib.suppress(ValueError):
            day = dt.date.fromisoformat(value)
            if day.isoformat() == value:
                return day
        raise ValueError(f"{value!r} is no YYYY-MM-DD date")
    raise ValueError(
        "must be a date, not a timestamp"
        if isinstance(value, dt.datetime)
        else "is required and must be a YYYY-MM-DD date"
    )
