"""The compose service of the shared target: commands in it and its removal."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .compose import Compose

SERVICE = "target"
RESOLVER = "target-resolver"
NFS_DETACH = "scripts/tests/deploy/swarm/utils/unmount/nfs_mounts.sh"
COMMAND_LIMIT_S = 120
ENGINE_STOP_LIMIT_S = 60
DETACH_LIMIT_S = 120
REMOVE_LIMIT_S = 300
VOLUME_LIMIT_S = 60
REPORT_LIMIT_S = 30


def in_target(
    compose: Compose, *cmd: str, capture: bool, check: bool
) -> subprocess.CompletedProcess:
    """Run one command in the target.

    Args:
        compose: the development stack the target belongs to.
        cmd: the command and its arguments.
        capture: return its output instead of showing it.
        check: raise when it fails.

    Raises:
        TimeoutExpired: the target gave no answer within the limit.
    """
    return compose.run(
        ["exec", "-T", SERVICE, *cmd],
        capture=capture,
        check=check,
        limit_s=COMMAND_LIMIT_S,
    )


def _release_shares(compose: Compose, container: str) -> None:
    """Detach the target's NFS shares while the server it may run still answers.

    A machine that serves NFS mounts its own export, and that mount retries
    for ever, so a stop that ends the server first leaves processes behind
    that the kernel cannot end.

    Args:
        compose: the development stack the target belongs to.
        container: the target's container name.
    """
    shares = in_target(
        compose,
        "findmnt",
        "--noheadings",
        "--list",
        "--output",
        "TARGET",
        "--types",
        "nfs,nfs4",
        capture=True,
        check=False,
    ).stdout.split()
    if not shares:
        return
    print(f">>> Detaching {', '.join(shares)} in {container} before its server stops")
    in_target(
        compose,
        "timeout",
        str(ENGINE_STOP_LIMIT_S),
        "systemctl",
        "stop",
        "docker.socket",
        "docker",
        capture=False,
        check=False,
    )
    subprocess.run(
        ["bash", str(compose.repo_root / NFS_DETACH), container],
        check=True,
        timeout=DETACH_LIMIT_S,
    )


def _hanging(container: str) -> str:
    """Name the processes of a container that the kernel cannot end.

    Args:
        container: the container's name.

    Returns:
        Each one with its process id, its state, the kernel function it waits
        in and its program, or why there is no list.
    """
    try:
        table = subprocess.run(
            ["docker", "top", container, "-eo", "pid,stat,wchan:32,comm"],
            capture_output=True,
            text=True,
            check=False,
            timeout=REPORT_LIMIT_S,
        )
    except subprocess.TimeoutExpired:
        return f"unknown, docker top gave no answer within {REPORT_LIMIT_S} s"
    if table.returncode != 0:
        return f"unknown, {table.stderr.strip()}"
    rows = [line.split() for line in table.stdout.splitlines()[1:]]
    stuck = [" ".join(row) for row in rows if "".join(row[1:2]).startswith("D")]
    return ", ".join(stuck) or "none"


def remove(compose: Compose, prefix: str) -> None:
    """Remove the target, its resolver and its Docker volume.

    Args:
        compose: the development stack the target belongs to.
        prefix: what the names of the stack's containers and volumes start with.

    Raises:
        RuntimeError: Docker refused to remove the target, or gave no answer
            within the limit.
    """
    container = f"{prefix}-{SERVICE}"
    _release_shares(compose, container)
    try:
        compose.run(
            ["rm", "--stop", "--force", "--volumes", SERVICE, RESOLVER],
            limit_s=REMOVE_LIMIT_S,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(
            f"Docker did not remove {container}: {error}. Processes in it that the"
            f" kernel cannot end: {_hanging(container)}. One that waits for an NFS"
            " server that is gone ends only when Docker restarts on this host."
        ) from error
    subprocess.run(
        ["docker", "volume", "rm", "--force", f"{prefix}-target-docker"],
        check=True,
        timeout=VOLUME_LIMIT_S,
    )
