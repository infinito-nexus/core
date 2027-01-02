from __future__ import annotations

from itertools import chain
from operator import itemgetter

_EVENT = "event"
_REPOSITORY = "repository"
_SIDES = ("left", "right")


def _of(kind: str, state: dict) -> list[dict]:
    return [pair for pair in state["pairs"] if pair["kind"] == kind]


def _forgotten(events: list[dict], older: list[dict]) -> list[dict]:
    """Args:
        events: what the newest state knows.
        older: the states before it, the oldest one first.

    Returns:
        The events only an older state knows, by their record and by their number.
    """
    taken = {side: {pair[side] for pair in events} for side in _SIDES}
    found = []
    for pair in chain.from_iterable(_of(_EVENT, state) for state in reversed(older)):
        if all(pair[side] not in taken[side] for side in _SIDES):
            found.append(pair)
            for side in _SIDES:
                taken[side].add(pair[side])
    return found


def atmo_bridge_memory(states: list[dict | None]) -> dict:
    """Args:
        states: what the volume of the former bridge holds on each host it ran on,
            ``None`` for a host without one; ``at`` is the last cycle of the bridge
            there, ``pairs`` are its events and repositories.

    Returns:
        The state of the host whose bridge ran last, with every event that only an
        older volume knows. The repository of such an event has no revision, so the
        sync compares it again and deletes the event when its record is gone. An
        empty dict when no host has a volume.
    """
    held = sorted((state for state in states if state), key=itemgetter("at"))
    if not held:
        return {}
    *older, newest = held
    events = _of(_EVENT, newest)
    found = _forgotten(events, older)
    again = {pair["left"].removeprefix("at://").partition("/")[0] for pair in found}
    settled = [pair for pair in _of(_REPOSITORY, newest) if pair["left"] not in again]
    return {**newest, "pairs": [*events, *found, *settled]}


class FilterModule:
    def filters(self):
        return {"atmo_bridge_memory": atmo_bridge_memory}
