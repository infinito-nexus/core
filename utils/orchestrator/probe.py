"""The host and translation-lane load the cron tick folds into its actions.

Each tick reads ``/proc/stat`` and, when a lane container and an engine socket
are named, the lane's ``GET /containers/<lane>/stats`` through the read-only
socket proxy, and pairs them with the previous tick into one
``sample.lane_sample``. The probe never judges the GPU: the proxy reads nothing
that would separate the lane's own GPU share, so the GPU half counts as met.
"""

from __future__ import annotations

import json
import os
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING

from utils.docker.engine import Engine, EngineError
from utils.orchestrator import sample

if TYPE_CHECKING:
    from collections.abc import Callable

    from utils.orchestrator.load import Load

PROC_STAT = Path("/proc/stat")
LANE_ABSENT = 404
REPORTED_ABSENT: set[str] = set()


def cpu_percent(stats: dict) -> float:
    """Return the container's CPU use the way ``docker stats`` prints it, 100
    per CPU; ``0`` when no CPU or system time passed, as for a stopped one.

    Args:
        stats: the ``GET /containers/<name>/stats?stream=false`` answer.
    """
    now, before = stats["cpu_stats"], stats["precpu_stats"]
    used = now["cpu_usage"]["total_usage"] - before["cpu_usage"]["total_usage"]
    system_now = now.get("system_cpu_usage") or 0
    system = system_now - (before.get("system_cpu_usage") or 0)
    percpu = now["cpu_usage"].get("percpu_usage") or []
    online = now.get("online_cpus") or len(percpu)
    if used <= 0 or system <= 0:
        return 0.0
    return 100.0 * used / system * online


def stats_line(stats: dict, container: str) -> str:
    """Return the ``docker stats --format '{{json .}}'`` line of the lane that
    ``sample.lane_cpu`` reads.

    Args:
        stats: the ``GET /containers/<name>/stats?stream=false`` answer.
        container: the lane container's name.
    """
    return json.dumps({"Name": container, "CPUPerc": f"{cpu_percent(stats):.2f}%"})


def _absent(container: str, log: Callable[..., None]) -> None:
    if container not in REPORTED_ABSENT:
        REPORTED_ABSENT.add(container)
        log("lane_absent", container=container)


def lane_load(
    previous: str | None,
    *,
    container: str | None,
    engine_socket: str | None,
    timeout: int,
    log: Callable[..., None],
) -> tuple[str, tuple[Load, Load] | None, bool]:
    """Return this tick's ``/proc/stat`` text, the lane sample paired with
    ``previous`` (None on the first tick, without a container or socket, for
    an absent lane or on an unreadable reading) and whether the GPU is judged,
    which is never.

    Args:
        previous: the ``/proc/stat`` text of the last tick, None on the first.
        container: the translation lane container; empty measures nothing.
        engine_socket: the filtered engine socket the socket proxy serves;
            empty measures nothing.
        timeout: seconds each socket step of the engine call may stall.
        log: the server's event logger, told once when the lane is absent
            and on every unreadable reading.
    """
    with PROC_STAT.open(encoding="utf-8") as handle:
        current = handle.read()
    if previous is None or not container or not engine_socket:
        return current, None, False
    path = f"/containers/{urllib.parse.quote(container, safe='')}/stats"
    try:
        stats = Engine(engine_socket, timeout).call(
            "GET", path, query={"stream": "false"}
        )
    except EngineError as error:
        if error.status == LANE_ABSENT:
            _absent(container, log)
        else:
            log("load_unreadable", error=type(error).__name__, status=error.status)
        return current, None, False
    REPORTED_ABSENT.discard(container)
    try:
        pair = sample.lane_sample(
            stat_before=previous,
            stat_after=current,
            stats=stats_line(stats, container),
            container=container,
            cpus=os.cpu_count(),
        )
    except (KeyError, TypeError, ValueError, StopIteration) as error:
        log("load_unreadable", error=type(error).__name__)
        return current, None, False
    return current, pair, False
