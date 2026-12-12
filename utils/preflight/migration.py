"""Plan which compose stacks a network migration stops."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def migration_stacks(
    listings: Mapping[str, Iterable[str]],
    compositions: str,
    entities: Iterable[str],
) -> dict[str, list[str]]:
    """Split the containers on the moved networks by the stack that holds them.

    Args:
        listings: network name -> the lines of ``container ps --all --filter
            network=<name>``, formatted as ``<names>\\t<compose working dir>``.
        compositions: ``DIR_COMPOSITIONS`` with every symbolic link resolved,
            as the compose wrapper resolves an instance directory.
        entities: the entities whose stacks the deploy brings up again; a
            stack directory is named after its entity.

    Returns:
        ``stacks``: the sorted compose working directories directly below
        ``compositions``, which the migration stops.
        ``stranded``: the sorted stacks among them whose entity the deploy
        does not bring up again.
        ``strangers``: one entry per container no such stack holds, which the
        migration must not touch.
    """
    base = PurePosixPath(compositions)
    returning = set(entities)
    stacks: set[str] = set()
    strangers: list[str] = []
    for network, lines in sorted(listings.items()):
        for line in lines:
            name, _, working_dir = line.partition("\t")
            if working_dir and PurePosixPath(working_dir).parent == base:
                stacks.add(working_dir)
            else:
                strangers.append(f"container '{name}' on network '{network}'")
    return {
        "stacks": sorted(stacks),
        "stranded": sorted(
            stack for stack in stacks if PurePosixPath(stack).name not in returning
        ),
        "strangers": strangers,
    }
