"""INFINITO_IP_RANGE and INFINITO_IP_RANGE6: the dynamic IPAM pools of the
compose stack's bridge.

Docker hands every container that joins the bridge without an
``ipv4_address`` or ``ipv6_address`` the lowest free address of the pool.
Worktree stacks join the primary's network as the cache network, so without a
pool they took the primary's static addresses below .128. Each pool is the
upper half of its final subnet; every static address sits in the lower half.
"""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from utils.env.context import EnvBuilder

KEY = "INFINITO_IP_RANGE"
SUBNET_KEY = "INFINITO_SUBNET"
COMMENT = "Dynamic IPAM pool of INFINITO_SUBNET (its upper half); every static IP of the stack sits below it."
KEY6 = "INFINITO_IP_RANGE6"
SUBNET6_KEY = "INFINITO_SUBNET6"
COMMENT6 = "Dynamic IPv6 IPAM pool of INFINITO_SUBNET6 (its upper half); every static IPv6 of the stack sits below it."
LAB_KEY6 = "INFINITO_SWARM_LAB_IP_RANGE6"
LAB_SUBNET6_KEY = "INFINITO_SWARM_LAB_SUBNET6"
LAB_COMMENT6 = "Dynamic IPv6 IPAM pool of INFINITO_SWARM_LAB_SUBNET6 (its upper half); every node's static IPv6 sits below it."


def upper_half(subnet: str) -> str:
    """Return the upper half of ``subnet``.

    Args:
        subnet: a CIDR such as ``172.30.0.0/24`` or ``fd53:73a7:1db0::/64``.

    Returns:
        The CIDR of its upper half, e.g. ``172.30.0.128/25``.
    """
    network = ipaddress.ip_network(subnet, strict=True)
    return str(list(network.subnets(prefixlen_diff=1))[1])


def finalize(eb: EnvBuilder) -> None:
    for key, subnet_key, comment in (
        (KEY, SUBNET_KEY, COMMENT),
        (KEY6, SUBNET6_KEY, COMMENT6),
        (LAB_KEY6, LAB_SUBNET6_KEY, LAB_COMMENT6),
    ):
        subnet = eb.get(subnet_key)
        if subnet:
            eb.set(key, upper_half(subnet), comment=comment)
