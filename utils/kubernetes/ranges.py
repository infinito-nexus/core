"""Compare addresses of a cluster with the ranges no app reaches as internet.

Trip-wire: ``library/kubernetes_probe.py`` imports it as
``ansible.module_utils.kubernetes.ranges``, and Ansible ships it to the target
without the rest of the repository. It may import nothing from ``utils``.
"""

from __future__ import annotations

from ipaddress import ip_network
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def left_out(closed: Iterable[str], places: Mapping[str, str]) -> list[str]:
    """
    Args:
        closed: the value of ``NETWORK_KUBERNETES_CLOSED_CIDRS``.
        places: an address or a range of the cluster by what it stands for.

    Returns:
        A line per place that lies in none of the closed ranges.
    """
    ranges = [ip_network(item, strict=False) for item in closed]
    lines = []
    for what, address in places.items():
        place = ip_network(address, strict=False)
        if not any(
            place.version == item.version and place.subnet_of(item) for item in ranges
        ):
            lines.append(
                f"NETWORK_KUBERNETES_CLOSED_CIDRS leaves out {address}, {what}, so "
                "every app would reach it as part of the internet"
            )
    return lines
