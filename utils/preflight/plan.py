"""Check that the ranges of the deployment's address plan stay disjoint, and
that the hosts of one swarm derive the same plan."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.networks.plan import overlaps, ula_blocks

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def _pool_bases(
    owner: str, pools: Sequence[Mapping[str, Any]]
) -> list[tuple[str, str]]:
    bases: list[tuple[str, str]] = []
    for pool in pools:
        if not isinstance(pool, dict) or not pool.get("base"):
            raise ValueError(f"{owner} entry without a base: {pool!r}")
        bases.append((owner, str(pool["base"])))
    return bases


def address_plan_errors(
    role_pool: str,
    docker_pools: Sequence[Mapping[str, Any]],
    tor_virtual: str,
    mesh_pool: str,
    nested_docker_pools: Sequence[Mapping[str, Any]],
    nested_docker_bip: str,
    ula_prefix: str,
) -> list[str]:
    """Every overlap between two ranges of the address plan.

    Args:
        role_pool: ``NETWORK_ROLE_INDEX_POOL``.
        docker_pools: ``NETWORK_DOCKER_ADDRESS_POOLS``.
        tor_virtual: ``NETWORK_TOR_VIRTUAL_CIDR``.
        mesh_pool: ``NETWORK_MESH_POOL``.
        nested_docker_pools: ``NETWORK_NESTED_DOCKER_ADDRESS_POOLS``.
        nested_docker_bip: ``NETWORK_NESTED_DOCKER_BIP``.
        ula_prefix: ``NETWORK_ULA_PREFIX``; its fixed blocks join the IPv6
            side of the plan, and an empty one leaves the plan IPv4 only.

    Returns:
        One message per overlapping pair, or the reason a range is unusable;
        empty when every range stays clear of every other.
    """
    try:
        ranges = [
            ("NETWORK_ROLE_INDEX_POOL", role_pool),
            *_pool_bases("NETWORK_DOCKER_ADDRESS_POOLS", docker_pools),
            ("NETWORK_TOR_VIRTUAL_CIDR", tor_virtual),
            ("NETWORK_MESH_POOL", mesh_pool),
            *_pool_bases("NETWORK_NESTED_DOCKER_ADDRESS_POOLS", nested_docker_pools),
            ("NETWORK_NESTED_DOCKER_BIP", nested_docker_bip),
        ]
        if ula_prefix:
            ranges.extend(
                (f"the {name} block of NETWORK_ULA_PREFIX", block)
                for name, block in ula_blocks(ula_prefix).items()
            )
        return overlaps(ranges)
    except ValueError as exc:
        return [str(exc)]


def plan_disagreements(settings: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Every address plan variable the hosts of one swarm set differently.

    Args:
        settings: host name to the address plan variables as that host sets
            them.

    Returns:
        One message per variable that holds more than one value, naming the
        hosts behind each value; empty when every host agrees.
    """
    holders: dict[str, dict[str, list[str]]] = {}
    for host, variables in sorted(settings.items()):
        for name, value in variables.items():
            holders.setdefault(name, {}).setdefault(str(value), []).append(host)
    return [
        f"{name} differs between the hosts of the swarm: "
        + "; ".join(
            f"{', '.join(hosts)} set {value!r}"
            for value, hosts in sorted(values.items())
        )
        for name, values in sorted(holders.items())
        if len(values) > 1
    ]
