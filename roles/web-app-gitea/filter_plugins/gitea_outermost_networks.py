from __future__ import annotations

import ipaddress
from typing import Any


def gitea_outermost_networks(networks: list[str]) -> list[str]:
    """
    Args:
        networks: IPv4 and IPv6 addresses and CIDR blocks.

    Returns:
        The fewest CIDR blocks that hold exactly the same addresses, IPv4
        before IPv6, each family in order.
    """
    parsed = [ipaddress.ip_network(network) for network in networks]
    return [
        str(block)
        for version in (4, 6)
        for block in ipaddress.collapse_addresses(
            network for network in parsed if network.version == version
        )
    ]


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {"gitea_outermost_networks": gitea_outermost_networks}
