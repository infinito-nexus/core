"""Validate the private IPv6 /48 of a deployment (RFC 4193)."""

from __future__ import annotations

import ipaddress

ULA_LENGTH = 48
_LOCAL_ULA = ipaddress.IPv6Network("fd00::/8")
_ZERO_GLOBAL_ID = ipaddress.IPv6Network("fd00::/48")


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
