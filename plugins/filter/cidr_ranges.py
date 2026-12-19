from __future__ import annotations

import ipaddress


def cidr_ranges(cidrs: list[str]) -> list[str]:
    """Return each network of ``cidrs`` as its inclusive ``first-last`` range.

    Args:
        cidrs: IPv4 or IPv6 networks in CIDR notation; host bits must be zero.

    Returns:
        ``"<first address>-<last address>"`` per network, in input order, the
        shape coturn's ``--denied-peer-ip`` and ``--allowed-peer-ip`` accept.
    """
    networks = [ipaddress.ip_network(cidr) for cidr in cidrs]
    return [f"{network[0]}-{network[-1]}" for network in networks]


class FilterModule:
    def filters(self):
        return {"cidr_ranges": cidr_ranges}
