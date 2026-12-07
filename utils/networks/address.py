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


def is_global_ip(value) -> bool:
    """Return whether ``value`` is one globally routable unicast IP address.

    Python's ``is_global`` is true for multicast scopes such as ``ff02::1``
    and ``224.0.0.1``, and for IPv4-mapped IPv6 addresses of public hosts;
    neither is an address a host serves on.

    Args:
        value: anything; a string holding an IPv4 or IPv6 address is the only
            input that can return ``True``.

    Returns:
        ``False`` for ``None``, an empty or unparsable string, a network, and
        every loopback, private, link-local, documentation, multicast,
        IPv4-mapped or other special-purpose address.
    """
    if not isinstance(value, str):
        return False
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped is not None:
        return False
    return address.is_global and not address.is_multicast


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
