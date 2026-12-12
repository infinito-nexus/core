"""Validate the private IPv6 /48 of a deployment (RFC 4193)."""

from __future__ import annotations

import ipaddress
import secrets

ULA_LENGTH = 48
GLOBAL_ID_BITS = 40
_LOCAL_ULA = ipaddress.IPv6Network("fd00::/8")
_ZERO_GLOBAL_ID = ipaddress.IPv6Network("fd00::/48")


def generate_ula_prefix() -> str:
    """Draw a fresh RFC 4193 /48 with a random 40-bit global ID.

    Returns:
        The prefix in CIDR notation, e.g. ``fd3c:9a51:7e02::/48``; never the
        all-zero global ID ``fd00::/48``.
    """
    global_id = 0
    while not global_id:
        global_id = secrets.randbits(GLOBAL_ID_BITS)
    address = int(_LOCAL_ULA.network_address) | (global_id << 80)
    return str(ipaddress.IPv6Network((address, ULA_LENGTH)))


def is_local_ula(address: str) -> bool:
    """Whether ``address`` is an IPv6 address inside ``fd00::/8``.

    Args:
        address: any string; one that is no IP address is no ULA.
    """
    try:
        return ipaddress.ip_address(address) in _LOCAL_ULA
    except ValueError:
        return False


def ula_prefix_error(prefix: str) -> str | None:
    """Why ``prefix`` is no usable deployment ULA, or ``None`` when it is.

    Args:
        prefix: the value of ``NETWORK_ULA_PREFIX``.

    Returns:
        A message naming the defect: empty, not an IPv6 network, host bits
        set, not a /48, outside ``fd00::/8``, or the all-zero global ID
        ``fd00::/48`` that RFC 4193 forbids because every deployment would
        share it.
    """
    if not prefix:
        return "NETWORK_ULA_PREFIX is empty"
    try:
        network = ipaddress.ip_network(prefix, strict=True)
    except ValueError as exc:
        return f"NETWORK_ULA_PREFIX {prefix!r} is no network: {exc}"
    if network.version != 6:
        return f"NETWORK_ULA_PREFIX {prefix!r} is not IPv6"
    if network.prefixlen != ULA_LENGTH:
        return f"NETWORK_ULA_PREFIX {prefix!r} is not a /{ULA_LENGTH}"
    if not network.subnet_of(_LOCAL_ULA):
        return f"NETWORK_ULA_PREFIX {prefix!r} lies outside {_LOCAL_ULA}"
    if network == _ZERO_GLOBAL_ID:
        return f"NETWORK_ULA_PREFIX {prefix!r} has no random global ID"
    return None
