"""The load figures the scheduler tick reads, parsed from what the host prints.

The host's CPU comes from two ``/proc/stat`` reads one tick apart, the
translation lane's own CPU from one ``docker stats --no-stream --format
'{{json .}}'`` line of its container. ``lane_sample`` folds them into the
``(host, lane)`` pair ``load.conditions`` judges, so the lane's own load never
pauses it. The GPU is not sampled: both GPU figures are ``0``, so the GPU half
of the day rule counts as met.
"""

from __future__ import annotations

import json

from utils.orchestrator.load import Load

_STAT_FIELDS = 8
_IDLE, _IOWAIT = 3, 4


def _cpu_times(stat: str) -> tuple[int, int]:
    line = next(row for row in stat.splitlines() if row.startswith("cpu "))
    values = [int(value) for value in line.split()[1 : _STAT_FIELDS + 1]]
    return sum(values), values[_IDLE] + values[_IOWAIT]


def cpu_percent(before: str, after: str) -> float:
    """Return the host's CPU use between two ``/proc/stat`` reads, in percent
    of its whole capacity; ``0`` when no time passed.

    Args:
        before: the earlier ``/proc/stat`` text.
        after: the later ``/proc/stat`` text.
    """
    total_before, idle_before = _cpu_times(before)
    total_after, idle_after = _cpu_times(after)
    elapsed = total_after - total_before
    if elapsed <= 0:
        return 0.0
    return 100.0 * (elapsed - (idle_after - idle_before)) / elapsed


def lane_cpu(stats: str, container: str, cpus: int) -> float:
    """Return the lane container's CPU use as a share of the host's whole
    capacity, in percent; ``0`` when the container is not running.

    Args:
        stats: the ``docker stats --no-stream --format '{{json .}}'`` lines.
        container: the lane container's name.
        cpus: the host's CPU count; ``docker stats`` counts each CPU as 100 %.
    """
    for line in stats.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["Name"] == container:
            return float(row["CPUPerc"].rstrip("%")) / cpus
    return 0.0


def lane_sample(
    *,
    stat_before: str,
    stat_after: str,
    stats: str,
    container: str,
    cpus: int,
) -> tuple[Load, Load]:
    """Return the ``(host, lane)`` pair of one tick.

    Args:
        stat_before: the ``/proc/stat`` text of the previous tick.
        stat_after: the ``/proc/stat`` text of this tick.
        stats: the ``docker stats`` JSON lines.
        container: the lane container's name.
        cpus: the host's CPU count.
    """
    host = Load(cpu_percent(stat_before, stat_after), 0.0)
    lane = Load(lane_cpu(stats, container, cpus), 0.0)
    return host, lane
