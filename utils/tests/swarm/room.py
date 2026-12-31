from __future__ import annotations

import os
import shutil
import time

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.tests.swarm.extend_inventory import SWARM_NODES
from utils.tests.swarm.run import run_step

_GENERAL = PROJECT_ROOT / "group_vars/all/00_general.yml"
_COMPOSE_ROLE = PROJECT_ROOT / "roles/sys-svc-compose"
_PRUNE = _COMPOSE_ROLE / "files/shell/prune.sh"
_SETTLE_ROUNDS = 32
_SETTLE_SECONDS = 15


def _prune_settings() -> tuple[int, int]:
    """
    Returns:
        The free floor of sys-svc-compose in MiB and the percent of it below
        which a prune repeats.
    """
    services = load_yaml_any(str(_COMPOSE_ROLE / ROLE_FILE_META_SERVICES))
    prune = services["svc-compose"]["prune"]
    return prune["free_floor_mib"], prune["repeat_below_percent"]


def _prune_command(node: str, *, floor_mib: int, percent: int) -> list[str]:
    """
    Args:
        node: container name of the swarm node.
        floor_mib: free floor of sys-svc-compose.
        percent: share of the floor below which the runner's disk or the
            node's Docker data gets pruned.

    Returns:
        The argv that prunes the node.
    """
    settings = {
        "PRUNE_FREE_FLOOR_MIB": floor_mib,
        "PRUNE_REPEAT_BELOW_PERCENT": percent,
        "PRUNE_LAST_FREE_MIB": floor_mib,
    }
    return [
        *("docker", "exec"),
        *(arg for key, value in settings.items() for arg in ("-e", f"{key}={value}")),
        *(node, "bash", "-c", read_text(str(_PRUNE)), _PRUNE.name),
        load_yaml_any(str(_GENERAL))["CONTAINER_PRUNE_KEEP_LABEL"],
    ]


def _wait_for_late_blocks(goal_mib: int) -> None:
    """
    Args:
        goal_mib: free MiB on the runner that end the wait early.
    """
    for _ in range(_SETTLE_ROUNDS):
        if _free_mib() >= goal_mib:
            break
        time.sleep(_SETTLE_SECONDS)
    print(f"=== swarm-matrix: {_free_mib()} MiB free on the runner ===", flush=True)


def _free_mib() -> int:
    return shutil.disk_usage("/").free // 2**20


def make_room() -> int:
    """
    Returns:
        The exit code of the first node whose prune failed, else 0.
    """
    floor_mib, percent = _prune_settings()
    for node in SWARM_NODES:
        rc = run_step(
            _prune_command(node, floor_mib=floor_mib, percent=percent),
            env=os.environ.copy(),
            label=f"make room on {node}",
        )
        if rc != 0:
            return rc
    _wait_for_late_blocks(floor_mib * percent // 100)
    return 0
