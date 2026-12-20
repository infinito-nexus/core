from __future__ import annotations

import contextlib
import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.eviction.docker import run_command

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from utils.cache.eviction.units import Unit

TIMEOUT_SECONDS = 600


def by_owner(
    units: Sequence[Unit], writers: frozenset[int]
) -> dict[tuple[int, int], list[Path]]:
    """Args:
        units: units the calling user may not remove.
        writers: the uids that write into the caches.

    Returns:
        Their paths, keyed by the uid and gid that own the directory holding the
        first path of each unit, whose write right a removal needs; a unit whose
        directory is gone or owned by a uid outside writers is left out, so a
        writer that swaps a path component for a symlink gains no rights it
        lacks.
    """
    grouped: dict[tuple[int, int], list[Path]] = {}
    for unit in units:
        try:
            info = os.lstat(unit.paths[0].parent)
        except FileNotFoundError:
            continue
        if info.st_uid in writers:
            grouped.setdefault((info.st_uid, info.st_gid), []).extend(unit.paths)
    return grouped


def remove_as_owners(
    units: Sequence[Unit],
    remove_as: Callable[[int, int, Sequence[Path]], None],
    writers: frozenset[int],
) -> list[Unit]:
    """Args:
        units: units the calling user may not remove, every path already checked
            to lie inside its cache.
        remove_as: removes paths with the rights of a uid and gid.
        writers: the uids that write into the caches; see :func:`by_owner`.

    Returns:
        The units of which a path remains.
    """
    for (uid, gid), paths in sorted(by_owner(units, writers).items()):
        remove_as(uid, gid, paths)
    return [unit for unit in units if any(os.path.lexists(path) for path in unit.paths)]


def identical_binds(mounts: Sequence[Mapping[str, object]]) -> list[Path]:
    """Args:
        mounts: the ``Mounts`` docker inspect reports for a container.

    Returns:
        The writable bind mounts it sees at their host path, below which a
        host path names the same file inside it.
    """
    return [
        Path(str(mount["Destination"]))
        for mount in mounts
        if mount.get("Type") == "bind"
        and mount.get("RW") is True
        and mount.get("Source") == mount.get("Destination")
    ]


def remove_in_runner(container: str, uid: int, gid: int, paths: Sequence[Path]) -> None:
    """
    Args:
        container: the infra runner.
        uid: the user the removal runs as inside it.
        gid: the group the removal runs as inside it.
        paths: the paths to remove; only those below a bind of
            :func:`identical_binds` reach ``rm``, on stdin, so their number is
            not bound by the argument limit, and a path that stays is left for
            the caller to find.
    """
    inspect = ["docker", "inspect", "--format", "{{json .Mounts}}", container]
    mounts = run_command(inspect)
    roots = identical_binds(json.loads(mounts)) if mounts else []
    bound = [path for path in paths if any(path.is_relative_to(r) for r in roots)]
    if not bound:
        return
    command = ["docker", "exec", "--interactive", "--user", f"{uid}:{gid}", container]
    command += ["xargs", "-0", "rm", "-rf", "--one-file-system", "--"]
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(
            command,
            input=b"\0".join(os.fsencode(path) for path in bound),
            capture_output=True,
            check=False,
            timeout=TIMEOUT_SECONDS,
        )
