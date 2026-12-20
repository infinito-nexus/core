"""The address plan of a deployment: role networks by index, ULA blocks.

A pool role network declares a stable ``index``. Its IPv4 network is slot
``index`` of the role pool, one /24 per slot, and its IPv6 network is /64
number ``index`` of the role /52 of the deployment's ULA /48. Neither family
is derived from the other, so either can move without renumbering the other.
"""

from __future__ import annotations

import functools
import ipaddress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks import STREAM_RELAY
from utils.networks.address import subnet_host
from utils.networks.ula import ula_prefix_error

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

NETWORKS_FILE = Path(PROJECT_ROOT) / "group_vars" / "all" / "08_networks.yml"
POOL_VARIABLE = "NETWORK_ROLE_INDEX_POOL"
IPV4_SLOT_PREFIX = 24
IPV6_SLOT_PREFIX = 64
HOST_SUFFIX = "_host"
ROLE_BLOCK = "role"
SWARM_BLOCK = "swarm"
ULA_BLOCKS: dict[str, tuple[int, int]] = {
    ROLE_BLOCK: (0x0000, 52),
    "docker": (0x1000, 52),
    SWARM_BLOCK: (0x2000, 56),
    "wireguard": (0x2100, 56),
    "nested_docker": (0x2200, 56),
}


def _ula(prefix: str) -> ipaddress.IPv6Network:
    error = ula_prefix_error(prefix)
    if error:
        raise ValueError(error)
    return ipaddress.IPv6Network(prefix)


def ula_blocks(ula_prefix: str) -> dict[str, str]:
    """The fixed blocks of the deployment /48.

    Args:
        ula_prefix: the deployment's ``NETWORK_ULA_PREFIX``.

    Returns:
        Block name to CIDR: ``role`` and ``docker`` are /52s at ``:0000`` and
        ``:1000``, ``swarm``, ``wireguard`` and ``nested_docker`` /56s at
        ``:2000``, ``:2100`` and ``:2200``.

    Raises:
        ValueError: ``ula_prefix`` is no usable deployment ULA.
    """
    base = int(_ula(ula_prefix).network_address)
    return {
        name: str(ipaddress.IPv6Network((base | (subnet_id << 64), length)))
        for name, (subnet_id, length) in ULA_BLOCKS.items()
    }


def slot_count(pool: str) -> int:
    """How many /24 slots the IPv4 role pool holds.

    Args:
        pool: the IPv4 role pool, e.g. ``10.192.0.0/12``.

    Raises:
        ValueError: ``pool`` is no IPv4 network of at most /24.
    """
    network = ipaddress.IPv4Network(pool, strict=True)
    if network.prefixlen > IPV4_SLOT_PREFIX:
        raise ValueError(f"role pool {pool} is smaller than one /{IPV4_SLOT_PREFIX}")
    return 2 ** (IPV4_SLOT_PREFIX - network.prefixlen)


def _checked_index(index: int, slots: int) -> int:
    if isinstance(index, bool) or not isinstance(index, int):
        raise TypeError(f"index {index!r} is no integer")
    if not 0 <= index < slots:
        raise ValueError(f"index {index} lies outside 0..{slots - 1}")
    return index


def role_ipv4_network(pool: str, index: int, prefixlen: int | None) -> str:
    """The IPv4 network of the role network with ``index``.

    Args:
        pool: the IPv4 role pool, e.g. ``10.192.0.0/12``.
        index: the role network's index.
        prefixlen: ``None`` for the whole /24 slot, or a longer prefix for a
            network that takes only the start of its slot, like 28.

    Returns:
        The network in CIDR notation, e.g. ``10.192.5.0/24`` for index 5.

    Raises:
        TypeError: ``index`` or ``prefixlen`` is no integer.
        ValueError: the index lies outside the pool or ``prefixlen`` outside
            24..30.
    """
    network = ipaddress.IPv4Network(pool, strict=True)
    slot = _checked_index(index, slot_count(pool))
    length = IPV4_SLOT_PREFIX if prefixlen is None else prefixlen
    if isinstance(length, bool) or not isinstance(length, int):
        raise TypeError(f"prefix length {length!r} is no integer")
    if not IPV4_SLOT_PREFIX <= length <= 30:
        raise ValueError(f"prefix length /{length} lies outside /24../30")
    start = int(network.network_address) + (slot << (32 - IPV4_SLOT_PREFIX))
    return str(ipaddress.IPv4Network((start, length)))


@functools.cache
def role_index_pool() -> str:
    """``NETWORK_ROLE_INDEX_POOL`` as ``group_vars/all/08_networks.yml`` ships it.

    Raises:
        ValueError: the file declares no literal pool.
    """
    data = load_yaml_any(str(NETWORKS_FILE), default_if_missing={}) or {}
    pool = data.get(POOL_VARIABLE) if isinstance(data, dict) else None
    if not isinstance(pool, str) or "{{" in pool:
        raise ValueError(f"{NETWORKS_FILE} declares no literal {POOL_VARIABLE}")
    return pool


def play_role_index_pool(variables: Mapping[str, Any], templar: Any) -> str:
    """``NETWORK_ROLE_INDEX_POOL`` as the play sets it.

    Args:
        variables: the play's variables. A caller outside a play passes none
            and gets the pool :func:`role_index_pool` reads.
        templar: renders a pool the play sets as a Jinja reference.

    Raises:
        ValueError: the pool is a reference and no templar is given.
    """
    if POOL_VARIABLE not in variables:
        return role_index_pool()
    pool = str(variables[POOL_VARIABLE]).strip()
    if "{{" not in pool:
        return pool
    if templar is None:
        raise ValueError(f"{POOL_VARIABLE} {pool!r} needs a templar to render")
    from ansible.template import trust_as_template

    return str(templar.template(trust_as_template(pool))).strip()


def local_subnet(local: Mapping[str, Any], pool: str) -> str:
    """The IPv4 network of a role's ``networks.local``.

    Args:
        local: the ``networks.local`` mapping of ``meta/networks.yml``. A
            literal ``subnet`` wins, which only an ``outside_pool`` network
            declares; otherwise ``index`` selects the slot and ``prefixlen``,
            when declared, narrows it, e.g. 28 for ``web-svc-api``.
        pool: the IPv4 role pool.

    Returns:
        The network in CIDR notation; empty when ``local`` declares neither.
    """
    subnet = str(local.get("subnet") or "").strip()
    if subnet:
        return subnet
    if "index" not in local:
        return ""
    return role_ipv4_network(pool, local["index"], local.get("prefixlen"))


def derive_local_networks(applications: dict[str, Any], pool: str) -> None:
    """Give every indexed ``networks.local`` and ``networks.overlay.stream_relay``
    the IPv4 ``subnet`` its slot of ``pool`` holds, and every local
    ``<name>_host`` the ``<name>`` address it names there, such as
    ``dns_resolver`` for ``dns_resolver_host``.

    Args:
        applications: the merged payload; each changed ``networks`` mapping is
            replaced by a copy, because the inventory overrides share them.
        pool: the play's ``NETWORK_ROLE_INDEX_POOL``.

    Raises:
        ValueError: a role's index, prefix length or host number does not
            fit its slot.
    """
    for application_id, config in applications.items():
        networks = config.get("networks") if isinstance(config, dict) else None
        if not isinstance(networks, dict):
            continue
        resolved = networks
        local = networks.get("local")
        if isinstance(local, dict) and "index" in local:
            try:
                derived = {**local, "subnet": local_subnet(local, pool)}
                for key, host in local.items():
                    if key.endswith(HOST_SUFFIX):
                        derived[key.removesuffix(HOST_SUFFIX)] = subnet_host(
                            derived["subnet"], host
                        )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{application_id} networks.local: {exc}") from exc
            resolved = {**resolved, "local": derived}
        overlay = networks.get("overlay")
        relay = overlay.get(STREAM_RELAY) if isinstance(overlay, dict) else None
        if isinstance(relay, dict) and "index" in relay:
            try:
                subnet = local_subnet(relay, pool)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"{application_id} networks.overlay.{STREAM_RELAY}: {exc}"
                ) from exc
            resolved = {
                **resolved,
                "overlay": {**overlay, STREAM_RELAY: {**relay, "subnet": subnet}},
            }
        if resolved is not networks:
            config["networks"] = resolved


def role_ipv6_network(ula_prefix: str, index: int) -> str:
    """The IPv6 /64 of the role network with ``index``.

    Args:
        ula_prefix: the deployment's ``NETWORK_ULA_PREFIX``.
        index: the role network's index.

    Returns:
        /64 number ``index`` of the role /52, e.g. ``fd3c:9a51:7e02:5::/64``.

    Raises:
        TypeError: ``index`` is no integer.
        ValueError: ``ula_prefix`` is no usable deployment ULA, or the index
            lies outside the role /52.
    """
    block = ipaddress.IPv6Network(ula_blocks(ula_prefix)[ROLE_BLOCK])
    slot = _checked_index(index, 2 ** (IPV6_SLOT_PREFIX - block.prefixlen))
    start = int(block.network_address) + (slot << (128 - IPV6_SLOT_PREFIX))
    return str(ipaddress.IPv6Network((start, IPV6_SLOT_PREFIX)))


def swarm_gwbridge_ipv6_network(ula_prefix: str) -> str:
    """The IPv6 network of ``docker_gwbridge`` on every Swarm node.

    Args:
        ula_prefix: the deployment's ``NETWORK_ULA_PREFIX``.

    Returns:
        The first /64 of the ``swarm`` /56, e.g. ``fd3c:9a51:7e02:2000::/64``.
        The bridge is local to its node and masquerades what leaves it, so
        every node takes the same one.

    Raises:
        ValueError: ``ula_prefix`` is no usable deployment ULA.
    """
    block = ipaddress.IPv6Network(ula_blocks(ula_prefix)[SWARM_BLOCK])
    return str(next(block.subnets(new_prefix=IPV6_SLOT_PREFIX)))


def next_free_index(used: Iterable[int], slots: int) -> int:
    """The lowest index no role network holds yet.

    Args:
        used: every index already declared.
        slots: how many indexes the plan holds.

    Raises:
        ValueError: every index is taken.
    """
    taken = set(used)
    for index in range(slots):
        if index not in taken:
            return index
    raise ValueError(f"all {slots} role network indexes are taken")


def overlaps(ranges: Iterable[tuple[str, str]]) -> list[str]:
    """Every pair of ranges of one family that overlap.

    Args:
        ranges: ``(owner, CIDR)`` pairs of IPv4 and IPv6 networks, mixed.

    Returns:
        One message per overlapping pair, in input order; empty when the
        ranges are disjoint.

    Raises:
        ValueError: a CIDR is malformed.
    """
    networks = [
        (owner, ipaddress.ip_network(cidr, strict=False)) for owner, cidr in ranges
    ]
    return [
        f"{first_owner} ({first}) overlaps {second_owner} ({second})"
        for position, (first_owner, first) in enumerate(networks)
        for second_owner, second in networks[position + 1 :]
        if first.version == second.version and first.overlaps(second)
    ]
