from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any

from utils.failover.checker import acks_between, audit
from utils.roles.db.faults.clients import HELD_PREFIX

if TYPE_CHECKING:
    from collections.abc import Mapping

    from utils.failover.checker import CheckerRun

HELD_WORDS = ("open", "asked", "answered", "closed", "works")
PAUSE_MS = 2000


def held_records(text: str) -> dict[str, int]:
    """
    Args:
        text: the output of a client that holds a connection.

    Returns:
        The first time of each word it printed.
    """
    found: dict[str, int] = {}
    for line in text.splitlines():
        word, _, stamp = line.strip().partition(" ")
        if word in HELD_WORDS and stamp.isdigit():
            found.setdefault(word, int(stamp))
    return found


def stuck(held: Mapping[str, Mapping[str, int]], *, writer_gone: bool) -> list[str]:
    """
    Args:
        held: what each client that held a connection printed.
        writer_gone: whether the fault ended every connection to the writer.

    Returns:
        The clients of the proxy that lost their connection and got no other
        one that works, and those that asked on the open one or whose writer
        is gone and heard nothing.
    """
    return [
        name
        for name, seen in held.items()
        if name.startswith(HELD_PREFIX)
        and "works" not in seen
        and (
            "closed" in seen
            or ("answered" not in seen and (writer_gone or "asked" in seen))
        )
    ]


def pauses(run: CheckerRun, since_ms: int) -> list[tuple[int, int]]:
    """
    Args:
        run: the records of a writing client.
        since_ms: the moment of the fault.

    Returns:
        Each stretch of more than two seconds without a confirmed write that
        ended after the fault, as the times of the writes around it.
    """
    stamps = sorted(run.acks.values())
    return [
        (before, after)
        for before, after in itertools.pairwise(stamps)
        if after > since_ms and after - before > PAUSE_MS
    ]


def outage_s(run: CheckerRun, since_ms: int) -> float | None:
    """
    Args:
        run: the records of a writing client.
        since_ms: the moment of the fault.

    Returns:
        The seconds from the fault to the first confirmed write after the last
        pause, 0 without a pause, None while no write is confirmed.
    """
    if not any(stamp > since_ms for stamp in run.acks.values()):
        return None
    ends = [after for _before, after in pauses(run, since_ms)]
    return (max(ends) - since_ms) / 1000 if ends else 0.0


def moved_s(run: CheckerRun, since_ms: int) -> float | None:
    """
    Args:
        run: the records of a writing client.
        since_ms: the moment of the fault.

    Returns:
        The seconds from the fault to the first write a new writer confirmed,
        the one after the first pause. None without a pause.
    """
    found = pauses(run, since_ms)
    return (found[0][1] - since_ms) / 1000 if found else None


def longest_gap(run: CheckerRun, since_ms: int) -> tuple[int, int]:
    """
    Args:
        run: the records of a writing client.
        since_ms: the moment of the fault.

    Returns:
        The times of the two confirmed writes with the longest time between
        them that ended after the fault, the fault itself without any.
    """
    stamps = sorted(run.acks.values())
    return max(
        (pair for pair in itertools.pairwise(stamps) if pair[1] > since_ms),
        key=lambda pair: pair[1] - pair[0],
        default=(since_ms, since_ms),
    )


def longest_gap_s(run: CheckerRun, since_ms: int) -> float:
    """
    Args:
        run: the records of a writing client.
        since_ms: the moment of the fault.

    Returns:
        The longest time between two confirmed writes that ended after it.
    """
    before, after = longest_gap(run, since_ms)
    return (after - before) / 1000


def unanswered_since(seen: Mapping[str, int], stopped_ms: int | None) -> int:
    """
    Args:
        seen: the first time of each word of a client whose connection ended.
        stopped_ms: when a planned change ended the writer, None when it runs on.

    Returns:
        The moment from which this client waited: the end of its connection, or
        before that its request, or the end of the writer that worked on it.
    """
    since = seen.get("asked", stopped_ms)
    if "answered" in seen or since is None:
        return seen["closed"]
    return min(seen["closed"], since)


def waited_s(
    run: CheckerRun,
    held: Mapping[str, Mapping[str, int]],
    since_ms: int,
    *,
    planned: bool,
    writer_gone: bool,
) -> float | None:
    """
    Args:
        run: the records of a writing client.
        held: what each client that held a connection printed.
        since_ms: the moment of the fault.
        planned: whether an administrator asked for the change. Then the time
            counts from the last write, and for a client that held a connection
            from the moment it got no answer any more.
        writer_gone: whether the fault may have ended every connection to the
            writer. Without a pause between the writes it did not.

    Returns:
        The seconds until the last client of the proxy worked again, None while
        one of them does not.
    """
    if stuck(held, writer_gone=writer_gone):
        return None
    writes = longest_gap_s(run, since_ms) if planned else outage_s(run, since_ms)
    if writes is None:
        return None
    ended = writer_gone and pauses(run, since_ms)
    stopped = longest_gap(run, since_ms)[0] if ended else None
    ends = [
        (seen["works"] - (unanswered_since(seen, stopped) if planned else since_ms))
        / 1000
        for name, seen in held.items()
        if name.startswith(HELD_PREFIX) and "works" in seen
    ]
    return max([writes, *ends])


def is_steady(run: CheckerRun, since_ms: int, now_ms: int, quiet_ms: int) -> bool:
    """
    Args:
        run: the records of a writing client.
        since_ms: the moment of the fault.
        now_ms: the moment of the question.
        quiet_ms: how long the writes have to go on.

    Returns:
        Whether writes are confirmed again and none failed for that long.
    """
    events = [*run.fails.values(), *(after for _before, after in pauses(run, since_ms))]
    last = max([since_ms, *(stamp for stamp in events if stamp > since_ms)])
    newest = max(run.acks.values(), default=0)
    return newest > last and now_ms - last >= quiet_ms


def goes_on(run: CheckerRun, since_ms: int) -> bool:
    """
    Args:
        run: the records of a writing client.
        since_ms: the moment of the fault.

    Returns:
        Whether the last write it tried was confirmed, and after the fault.
    """
    return max(run.acks.values(), default=0) > max([since_ms, *run.fails.values()])


def late_writes(cut: CheckerRun, moved_ms: int, joined_ms: int) -> list[int]:
    """
    Args:
        cut: the records of the client beside the writer that was cut off.
        moved_ms: the first confirmed write on the other side.
        joined_ms: the moment the server came back.

    Returns:
        The writes it got confirmed although the other side had a new writer.
    """
    return acks_between(cut, moved_ms, joined_ms)


def lost(run: CheckerRun) -> list[int] | None:
    """
    Args:
        run: the records of a writing client.

    Returns:
        The confirmed writes that are missing, None when it never read back.
    """
    return audit(run) if run.done else None


def ended_ms(run: CheckerRun, since_ms: int) -> int:
    """
    Args:
        run: the records of a writing client.
        since_ms: the moment of the fault.

    Returns:
        The last write the old writer confirmed, the one before the first
        pause. The fault itself without a pause.
    """
    found = pauses(run, since_ms)
    return found[0][0] if found else since_ms


def losses(run: CheckerRun, end_ms: int) -> dict[str, Any]:
    """
    Args:
        run: the records of a writing client.
        end_ms: the last write the old writer confirmed.

    Returns:
        The confirmed writes that are missing, and the seconds from the first
        of them to the end of the old writer, None when a later writer
        confirmed one of them.
    """
    missing = lost(run)
    stamps = [run.acks[seq] for seq in missing or []]
    if any(stamp > end_ms for stamp in stamps):
        return {"missing": missing, "missing_span_s": None}
    span = end_ms - min(stamps, default=end_ms)
    return {"missing": missing, "missing_span_s": span / 1000}


def counted(
    run: CheckerRun,
    held: Mapping[str, Mapping[str, int]],
    since_ms: int,
    *,
    planned: bool,
    writer_gone: bool,
) -> dict[str, Any]:
    """
    Args:
        run: what :func:`waited_s` takes, as all the others.

    Returns:
        The part of the record of a round that its clients give, with each time
        as seconds after the fault.
    """

    def after(stamp: int) -> float:
        return round((stamp - since_ms) / 1000, 1)

    return {
        "waited_s": waited_s(
            run, held, since_ms, planned=planned, writer_gone=writer_gone
        ),
        "outage_s": outage_s(run, since_ms),
        "longest_gap_s": longest_gap_s(run, since_ms),
        "pauses_s": [
            [after(stamp) for stamp in pair] for pair in pauses(run, since_ms)
        ],
        "confirmed": len(run.acks),
        **losses(run, ended_ms(run, since_ms)),
        "held": {
            name: {
                word: after(stamp) for word, stamp in seen.items() if stamp > since_ms
            }
            for name, seen in held.items()
        },
    }


def cut_side(
    cut: CheckerRun, other: CheckerRun, since_ms: int, joined_ms: int
) -> dict[str, Any]:
    """
    Args:
        cut: the records of the client beside the writer that was cut off.
        other: the records of the client on the other side.
        since_ms: the moment of the fault.
        joined_ms: the moment the server came back.

    Returns:
        What the side of the lost writer still got confirmed.
    """
    outage = moved_s(other, since_ms)
    moved = since_ms + round(outage * 1000) if outage else joined_ms
    during = [stamp for stamp in cut.acks.values() if since_ms < stamp < joined_ms]
    last = round((max(during) - since_ms) / 1000, 1) if during else None
    return {
        "confirmed_during_cut": len(during),
        "last_confirmed_s": last,
        "confirmed_after_the_move": len(late_writes(cut, moved, joined_ms)),
        **losses(cut, max(during, default=since_ms)),
    }
