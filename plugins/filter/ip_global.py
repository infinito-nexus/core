from __future__ import annotations

import ipaddress


def is_global_ip(value) -> bool:
    """Return whether ``value`` is one globally routable IP address.

    Args:
        value: anything; a string holding an IPv4 or IPv6 address is the only
            input that can return ``True``.

    Returns:
        ``False`` for ``None``, an empty or unparsable string, a network, and
        every loopback, private, link-local, documentation, IPv4-mapped or
        other special-purpose address.
    """
    if not isinstance(value, str):
        return False
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped is not None:
        return False
    return address.is_global


class FilterModule:
    def filters(self):
        return {"is_global_ip": is_global_ip}
