from __future__ import annotations

from collections.abc import Iterable, Mapping
from ipaddress import ip_network
from typing import Any

ANY = "any"
MESH = "mesh"
LAN = "lan"
DOCKER = "docker"
TOR = "tor"
BUILTIN_SOURCES = (ANY, MESH, LAN, DOCKER, TOR)
EVERY_ADDRESS = ("0.0.0.0/0", "::/0")


def normalised(cidrs: Iterable[Any]) -> list[str]:
    """
    Args:
        cidrs: CIDR strings; host bits are refused.

    Returns:
        Each CIDR once, in first-seen order.
    """
    seen: dict[str, None] = {}
    for cidr in cidrs:
        text = str(cidr).strip()
        if text:
            seen.setdefault(str(ip_network(text, strict=True)), None)
    return list(seen)


def docker0_slice(pools: Any) -> str:
    """
    Args:
        pools: ``NETWORK_DOCKER_ADDRESS_POOLS``, a list of ``{base, size}``.

    Returns:
        The subnet docker hands its default bridge, or an empty string.
    """
    first = pools[0] if isinstance(pools, (list, tuple)) and pools else {}
    base = str((first or {}).get("base") or "").strip()
    if not base:
        return ""
    network = ip_network(base, strict=True)
    size = first.get("size")
    return str(network if size is None else next(network.subnets(new_prefix=int(size))))


def builtin_sources(
    *,
    mesh_ranges: Iterable[Any],
    private_cidrs: Any,
    role_subnets: Iterable[Any],
    docker_address_pools: Any,
    live_subnets: Iterable[Any],
) -> dict[str, list[str]]:
    """
    Args:
        mesh_ranges: the ranges of ``lookup('mesh_ranges')``.
        private_cidrs: ``NETWORK_PRIVATE_CIDRS``, a mapping or a list.
        role_subnets: the allocated ``networks.local.subnet`` of the host's roles.
        docker_address_pools: ``NETWORK_DOCKER_ADDRESS_POOLS``.
        live_subnets: ``ACCESS_DOCKER_LIVE_SUBNETS``, the swarm subnets read live.
    """
    lan = (
        private_cidrs.values() if isinstance(private_cidrs, Mapping) else private_cidrs
    )
    return {
        ANY: list(EVERY_ADDRESS),
        MESH: normalised(mesh_ranges),
        LAN: normalised(lan or []),
        DOCKER: normalised(
            [*role_subnets, docker0_slice(docker_address_pools), *live_subnets]
        ),
        TOR: [],
    }
