from __future__ import annotations

import ipaddress
import json

from ansible.errors import AnsibleFilterError

from utils.sizes import docker_to_bytes

NETWORKS_PER_WORKSPACE = 2
DOCKER_POOLS = (
    ("172.17.0.0/16", 16),
    ("172.18.0.0/16", 16),
    ("172.19.0.0/16", 16),
    ("172.20.0.0/14", 16),
    ("172.24.0.0/14", 16),
    ("172.28.0.0/14", 16),
    ("192.168.0.0/16", 20),
)
KIB = 1024
MIB = 1024**2
AVAILABLE = "MemAvailable:"


def _pools(daemon: str) -> list[tuple[ipaddress.IPv4Network, int]]:
    configured = json.loads(daemon)
    pairs = (
        [(pool["Base"], int(pool["Size"])) for pool in configured]
        if configured
        else DOCKER_POOLS
    )
    pools = [(ipaddress.ip_network(base), size) for base, size in pairs]
    return [(base, size) for base, size in pools if base.version == 4]


def _taken(base, size: int, networks: list) -> set:
    slots = set()
    for network in networks:
        if network.version != base.version or not network.overlaps(base):
            continue
        inside = network if network.subnet_of(base) else base
        slots.update(
            [inside.supernet(new_prefix=size)]
            if inside.prefixlen >= size
            else inside.subnets(new_prefix=size)
        )
    return slots


def semaphore_free_networks(daemon: str, inspected: list[str]) -> int:
    """Args:
    daemon: ``DefaultAddressPools`` of ``container info`` as JSON; ``null``
        for a daemon without pools of its own, which hands out those Docker
        ships.
    inspected: one ``<name> <subnet>...`` line per local network.

    Returns:
        How many more bridge networks without a subnet of their own the
        daemon can create.
    """
    networks = [
        ipaddress.ip_network(subnet)
        for line in inspected
        for subnet in line.split()[1:]
    ]
    return sum(
        2 ** (size - base.prefixlen) - len(_taken(base, size, networks))
        for base, size in _pools(daemon)
    )


def semaphore_available_memory(meminfo: str) -> int:
    """Args:
    meminfo: ``/proc/meminfo`` of the stack host.

    Returns:
        The bytes a new program could take without swapping, as the kernel
        estimates them. Free, buffered and cached memory together are more,
        because they hold every tmpfs, among them the homes of the runners.
    """
    for line in meminfo.splitlines():
        if line.startswith(AVAILABLE):
            return int(line.split()[1]) * KIB
    raise AnsibleFilterError(f"semaphore_available_memory: {AVAILABLE} is missing")


def _count_shortages(others: int, rules: dict) -> list[str]:
    limit = int(rules["limit"])
    uids = int(rules["uid_end"]) - int(rules["uid_base"])
    found = []
    if others >= limit:
        found.append(
            f"{others} other workspaces are open and "
            f"services.semaphore.workspaces.limit allows {limit}"
        )
    if others >= uids:
        found.append(f"the {uids} UIDs of the workspace runners are all held")
    return found


def _network_shortages(needed: int, host: dict) -> list[str]:
    free = semaphore_free_networks(host["pools"], host["networks"])
    if free >= needed:
        return []
    return [
        (
            f"the address pools of Docker have {free} free networks and the "
            f"workspace takes {needed}, which NETWORK_DOCKER_ADDRESS_POOLS widens"
        )
    ]


def _reserve_shortages(host: dict, reserve: dict) -> list[str]:
    found = []
    for kind in ("memory", "disk"):
        kept = docker_to_bytes(reserve[kind])
        if int(host[kind]) < kept:
            found.append(
                f"{int(host[kind]) // MIB} MiB of {kind} are free and "
                f"services.semaphore.workspaces.reserve.{kind} keeps {kept // MIB} MiB"
            )
    return found


def semaphore_workspace_shortages(alias: str, host: dict, rules: dict) -> list[str]:
    """Args:
    alias: ``ws-<id>`` of the workspace ``apply`` runs for.
    host: what the stack host holds: ``uid_files``, the paths
        ``<workspaces>/ws-<id>/uid``; ``runners``, the names ``ws-<id>`` the
        database of Semaphore holds; ``pools`` and ``networks`` as
        :func:`semaphore_free_networks` reads them; ``memory`` and ``disk``,
        the free bytes.
    rules: ``limit`` and ``reserve`` of ``services.semaphore.workspaces``,
        ``uid_base``, the first UID of the workspace runners, and
        ``uid_end``, the first one after them.

    Returns:
        One line per reason the host has no room for the workspace. A
        workspace that holds its UID or its runner row is open, so neither the
        limit nor the reserve ends it; only a network it lost has to be free
        again. A restore brings back the row and not the UID.
    """
    for name in ("limit", "reserve", "uid_base", "uid_end"):
        if rules.get(name) in (None, ""):
            raise AnsibleFilterError(f"semaphore_workspace_shortages: {name} is unset")
    held = {path.rsplit("/", 2)[-2] for path in host["uid_files"]}
    held.update(host["runners"])
    own = [line for line in host["networks"] if line.startswith(f"semaphore-{alias}_")]
    needed = NETWORKS_PER_WORKSPACE - len(own)
    found = _network_shortages(needed, host) if needed > 0 else []
    if alias in held:
        return found
    return [
        *_count_shortages(len(held), rules),
        *found,
        *_reserve_shortages(host, rules["reserve"]),
    ]


class FilterModule:
    def filters(self):
        return {
            "semaphore_available_memory": semaphore_available_memory,
            "semaphore_workspace_shortages": semaphore_workspace_shortages,
        }
