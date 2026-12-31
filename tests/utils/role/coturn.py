"""Which peers a rendered coturn command refuses, compared the way coturn 4.19.2 does."""

from __future__ import annotations

import ipaddress
import re


def _rank(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> tuple[int, int]:
    return address.version, int(address)


def is_denied(command: str, peer: str) -> bool:
    """
    Args:
        command: the text that holds the ``--denied-peer-ip`` options.
        peer: the address a client asks the relay for.

    Returns:
        Whether one denied range matches. An unspecified bound counts as no
        bound, and every IPv4 address sorts before every IPv6 address.
    """
    address = ipaddress.ip_address(peer)
    for first, last in re.findall(r"--denied-peer-ip=([^\s-]+)-([^\s\"']+)", command):
        low, high = ipaddress.ip_address(first), ipaddress.ip_address(last)
        if (int(low) == 0 or _rank(low) <= _rank(address)) and (
            int(high) == 0 or _rank(address) <= _rank(high)
        ):
            return True
    return False
