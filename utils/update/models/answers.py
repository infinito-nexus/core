from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date
from typing import TYPE_CHECKING

from utils.models.checks import MAX_AGE_DAYS
from utils.update.models.bump import Bump

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from utils.update.models.bump import Answer

ANSWERS_FILE = "answers.json"
PLAN_FILE = "plan.json"


def read(path: Path) -> object:
    """
    Args:
        path: a JSON file of the updater's cache directory.

    Returns:
        Its content; None when the file does not exist yet.
    """
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")  # nocheck: cache-read rewritten
    return json.loads(text)


def write(path: Path, data: object) -> None:
    """
    Args:
        path: a JSON file of the updater's cache directory.
        data: what it holds from now on.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def remember(previous: Mapping, answers: Mapping[str, Answer], today: date) -> dict:
    """
    Args:
        previous: the cached answers of earlier runs.
        answers: `ident` to this run's answer.
        today: the day the updater runs.

    Returns:
        The cache with this run's answers: per model its ``pin`` and the day
        it was ``checked``, and while upstream has a newer pin that ``newer``
        and ``since``, the earliest of today, the day upstream names and the
        cached ``since`` of the same pin. A model this run did not answer
        keeps its cached entry.
    """
    merged = dict(previous)
    for ident, answer in answers.items():
        entry: dict = {"pin": answer.pin, "checked": today.isoformat()}
        if answer.newer:
            known = previous.get(ident) or {}
            days = [today, *([answer.since] if answer.since else [])]
            if known.get("pin") == answer.pin and known.get("since"):
                days.append(date.fromisoformat(known["since"]))
            entry.update(newer=answer.newer, since=min(days).isoformat())
        merged[ident] = entry
    return merged


def overdue(
    cached: Mapping,
    pins: Mapping[str, str],
    today: date,
    max_age_days: int = MAX_AGE_DAYS,
) -> list[str]:
    """
    Args:
        cached: the cached answers, as `remember` returns them.
        pins: `ident` to the pin each watched model carries now.
        today: the day the check runs.
        max_age_days: how long a pin may stay behind upstream.

    Returns:
        One line per model whose pin has not moved while upstream has had a
        newer same-family pin for longer than *max_age_days*.
    """
    found = []
    for ident, pin in sorted(pins.items()):
        entry = cached.get(ident) or {}
        if entry.get("pin") != pin or not entry.get("since"):
            continue
        days = (today - date.fromisoformat(entry["since"])).days
        if days > max_age_days:
            found.append(
                f"{ident}: {pin} is behind {entry['newer']} upstream for {days} "
                f"days, past {max_age_days}"
            )
    return found


def save_plan(path: Path, bumps: Iterable[Bump]) -> None:
    """
    Args:
        path: the plan file of the cache directory.
        bumps: every bump of this run.
    """
    write(path, [asdict(bump) for bump in bumps])


def load_plan(path: Path) -> list[Bump]:
    """
    Args:
        path: the plan file of the cache directory.

    Returns:
        The bumps the last planning run saved; empty when it saved none.
    """
    return [Bump(**entry) for entry in read(path) or []]
