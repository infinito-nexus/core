from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

TOPOLOGY_KEY = "INFINITO_SWARM_DB_TOPOLOGY"

_SHAPES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "standalone": (("MGR",), ("WRK1", "WRK2")),
    "ha": (("MGR", "MGR2", "MGR3"), ("WRK1",)),
}


def node_shape(
    names: Mapping[str, str], topology: str, *, prefix: str = ""
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return the swarm managers and workers of one lab shape.

    Args:
        names: the parsed ``default.env``; only the
            ``INFINITO_SWARM_<node>_NAME`` keys of the shape are read.
        topology: ``standalone`` (1 manager + 2 workers) or ``ha``
            (3 managers + 1 spare worker).
        prefix: the ``SWARM_NAME-`` prefix applied to every node name.

    Returns:
        ``(managers, workers)``; the first manager is the stack host.
    """
    if topology not in _SHAPES:
        raise SystemExit(
            f"{TOPOLOGY_KEY} must be {' or '.join(_SHAPES)}, got {topology!r}"
        )
    managers, workers = _SHAPES[topology]
    return (
        tuple(f"{prefix}{names[f'INFINITO_SWARM_{key}_NAME']}" for key in managers),
        tuple(f"{prefix}{names[f'INFINITO_SWARM_{key}_NAME']}" for key in workers),
    )


def node_addresses(
    names: Mapping[str, str], topology: str, *, prefix: str = ""
) -> dict[str, str]:
    """Return the lab address of every manager and worker of one lab shape.

    Args:
        names: as :func:`node_shape`; the ``INFINITO_SWARM_<node>_IP`` keys are
            read as well.
        topology: as :func:`node_shape`.
        prefix: as :func:`node_shape`.

    Returns:
        Node name to address, the managers first.
    """
    hosts = (
        host for group in node_shape(names, topology, prefix=prefix) for host in group
    )
    keys = (key for group in _SHAPES[topology] for key in group)
    return {
        host: names[f"INFINITO_SWARM_{key}_IP"]
        for host, key in zip(hosts, keys, strict=True)
    }
