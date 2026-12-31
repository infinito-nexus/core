from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

LICENSE_FILE = Path("LICENSE.md")
YEARS = 4
MARGIN = timedelta(hours=72)
_LINE = re.compile(r"^Change Date: (\d{4}-\d{2}-\d{2})$", re.MULTILINE)


def due(day: date) -> date:
    """
    Args:
        day: the stamp day; 29 February maps to 28 February.

    Returns:
        The Change Date for a stamp made on ``day``: four years later.
    """
    try:
        return day.replace(year=day.year + YEARS)
    except ValueError:
        return day.replace(year=day.year + YEARS, day=28)


def read(text: str) -> date:
    """
    Args:
        text: the content of LICENSE.md.

    Returns:
        The Change Date the text declares.

    Raises:
        ValueError: when the text holds no Change Date line or more than one.
    """
    found = _LINE.findall(text)
    if len(found) != 1:
        raise ValueError(
            f"expected one 'Change Date: YYYY-MM-DD' line, found {len(found)}"
        )
    return date.fromisoformat(found[0])


def in_time(declared: date, changed: datetime) -> bool:
    """
    Args:
        declared: the Change Date the licence names.
        changed: the moment in UTC at which the licence last changed.

    Returns:
        Whether the date belongs to a stamp made at that moment or at most
        ``MARGIN`` before it.
    """
    return due((changed - MARGIN).date()) <= declared <= due(changed.date())


def stamp(path: Path, day: date) -> bool:
    """
    Args:
        path: the licence file whose Change Date is rewritten.
        day: the stamp day.

    Returns:
        Whether the file changed.
    """
    with path.open(encoding="utf-8") as handle:
        text = handle.read()
    read(text)
    new = _LINE.sub(f"Change Date: {due(day).isoformat()}", text)
    if new == text:
        return False
    path.write_text(new, encoding="utf-8")
    return True


if __name__ == "__main__":
    state = "updated" if stamp(LICENSE_FILE, datetime.now(UTC).date()) else "current"
    with LICENSE_FILE.open(encoding="utf-8") as handle:
        current = handle.read()
    print(f"Change Date {state}: {read(current)}")
