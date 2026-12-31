from __future__ import annotations

from utils.networks.address import (
    cidr_ranges,
    container_range,
    subnet_host,
    turn_peers,
)


class FilterModule:
    def filters(self):
        return {
            "cidr_ranges": cidr_ranges,
            "container_range": container_range,
            "subnet_host": subnet_host,
            "turn_peers": turn_peers,
        }
