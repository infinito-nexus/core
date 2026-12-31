"""Derive an address-matching regex from a role's local subnet.

A swarm task is attached to several site-local networks at once, so a service
that must bind to one specific network cannot be told "pick a site-local
address" - it needs a matcher for the one subnet it owns.
"""

from __future__ import annotations

import ipaddress


def _octet_pattern(low: int, high: int) -> str:
    if low == high:
        return str(low)
    if (low, high) == (0, 255):
        return r"\d+"
    return "(" + "|".join(str(value) for value in range(low, high + 1)) + ")"


def subnet_address_regex(subnet: str) -> str:
    """Return a regex matching every address inside ``subnet``, and no other.

    A prefix mask leaves a contiguous run of low bits free, so per octet the
    addresses span exactly ``network_address`` to ``broadcast_address``. The
    cross product of those four ranges is the network, which makes the octet
    decomposition exact for any prefix length, aligned or not.

    Args:
        subnet: IPv4 network in CIDR notation, e.g. ``192.168.24.0/24``.

    Returns:
        A regex over dotted octets, e.g. ``192\\.168\\.24\\.\\d+`` for a /24 or
        ``192\\.168\\.(24|25)\\.\\d+`` for a /23.

    Raises:
        ValueError: the notation is malformed or carries host bits.
    """
    network = ipaddress.ip_network(subnet, strict=True)
    return r"\.".join(
        _octet_pattern(low, high)
        for low, high in zip(
            network.network_address.packed,
            network.broadcast_address.packed,
            strict=True,
        )
    )


def subnet_host(subnet: str, host: int) -> str:
    """Return host number ``host`` of the IPv4 ``subnet``.

    Args:
        subnet: IPv4 network in CIDR notation, e.g. ``192.168.41.0/24``.
        host: the offset from the network address; 1 is the gateway Docker
            takes, so the first one a service may hold is 2.

    Returns:
        The address, e.g. ``192.168.41.250`` for host 250 of a /24.

    Raises:
        TypeError: ``host`` is no integer.
        ValueError: the notation is malformed, carries host bits or is no IPv4
            network, or ``host`` lies outside 2 and the last address before the
            broadcast address.
    """
    network = ipaddress.IPv4Network(subnet, strict=True)
    if isinstance(host, bool) or not isinstance(host, int):
        raise TypeError(f"host {host!r} of {subnet} is no integer")
    if not 2 <= host <= network.num_addresses - 2:
        raise ValueError(
            f"host {host} lies outside 2..{network.num_addresses - 2} of {subnet}"
        )
    return str(network[host])


def container_range(subnet: str) -> str:
    """Return the ``first-last`` range Docker hands to the containers of ``subnet``.

    Args:
        subnet: IPv4 network in CIDR notation, e.g. ``192.168.105.240/28``.

    Returns:
        Every usable address but the gateway, which is the host itself, e.g.
        ``192.168.105.242-192.168.105.254``.

    Raises:
        ValueError: the notation is malformed, carries host bits, is no IPv4
            network, or the network is too small to hold a container.
    """
    last = ipaddress.IPv4Network(subnet, strict=True).num_addresses - 2
    return f"{subnet_host(subnet, 2)}-{subnet_host(subnet, last)}"


def cidr_ranges(cidrs: list[str]) -> list[str]:
    """Return each network of ``cidrs`` as its inclusive ``first-last`` range.

    Args:
        cidrs: IPv4 or IPv6 networks in CIDR notation; host bits must be zero.

    Returns:
        ``"<first address>-<last address>"`` per network, in input order, the
        shape coturn's ``--denied-peer-ip`` and ``--allowed-peer-ip`` accept.

    Raises:
        ValueError: a network is malformed or carries host bits, or it starts
            at ``::`` or is ``0.0.0.0/32``: coturn reads an unspecified bound
            as no bound, so the range would match addresses outside of it.
    """
    networks = [ipaddress.ip_network(cidr) for cidr in cidrs]
    for network in networks:
        if int(network[-1]) == 0 or network[0] == ipaddress.IPv6Address(0):
            raise ValueError(f"coturn reads {network} as a range without a bound")
    return [f"{network[0]}-{network[-1]}" for network in networks]


def turn_peers(applications: dict, roles: list[str]) -> list[str]:
    """Return the internal addresses a TURN server may relay to.

    Args:
        applications: the merged applications config.
        roles: the groups of the host; one that is no role counts for nothing.

    Returns:
        The sorted address of every role that declares
        ``networks.local.turn_peer_host``.

    Raises:
        TypeError: a host number is no integer.
        ValueError: a host number lies outside the subnet of its role.
    """
    peers = set()
    for role in roles:
        local = ((applications.get(role) or {}).get("networks") or {}).get("local")
        if local and "turn_peer_host" in local:
            peers.add(subnet_host(local["subnet"], local["turn_peer_host"]))
    return sorted(peers)


def subnet_gateway(subnet: str) -> str:
    """Return the address Docker assigns as the gateway of ``subnet``.

    Args:
        subnet: IPv4 network in CIDR notation, e.g. ``192.168.24.0/24``.

    Returns:
        The first usable address, e.g. ``192.168.24.1``.

    Raises:
        ValueError: the notation is malformed, carries host bits, or the network
            is too small to hold a gateway.
    """
    network = ipaddress.ip_network(subnet, strict=True)
    try:
        return str(network[1])
    except IndexError as exc:
        raise ValueError(
            f"subnet {subnet} is a /{network.prefixlen} and holds no gateway address"
        ) from exc
