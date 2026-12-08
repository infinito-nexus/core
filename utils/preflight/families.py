"""Check the IP family switch of a host against its facts."""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING

from utils.networks.address import is_global_ip
from utils.networks.ula import ula_prefix_error

if TYPE_CHECKING:
    from collections.abc import Sequence

FLAVORS: dict[tuple[str, ...], str] = {
    ("ipv4",): "legacy",
    ("ipv6", "ipv4"): "standard",
}


def flavor(families: Sequence[str]) -> str:
    """The flavor name of ``families``.

    Args:
        families: the value of ``NETWORK_IP_FAMILIES``.

    Raises:
        ValueError: ``families`` is neither ``[ipv4]`` nor ``[ipv6, ipv4]``.
    """
    key = tuple(families)
    if key not in FLAVORS:
        known = " or ".join(str(list(value)) for value in FLAVORS)
        raise ValueError(f"NETWORK_IP_FAMILIES {list(families)} is neither {known}")
    return FLAVORS[key]


def _same_address(left: str, right: str) -> bool:
    try:
        return ipaddress.ip_address(left) == ipaddress.ip_address(right)
    except ValueError:
        return False


def family_errors(
    families: Sequence[str],
    ip6: str,
    host_ipv6_addresses: Sequence[str],
    ipv6_default_routes: str,
    ula_prefix: str,
    swarm: bool,
) -> list[str]:
    """Every reason the host cannot run the flavor ``families`` selects.

    Args:
        families: the value of ``NETWORK_IP_FAMILIES``.
        ip6: ``networks.internet.ip6``.
        host_ipv6_addresses: ``ansible_facts['all_ipv6_addresses']``.
        ipv6_default_routes: the stdout of ``ip -6 route show default table
            all``. A default in any table passes, whether or not a policy rule
            selects it.
            ``ansible_facts['default_ipv6']`` is no substitute: Ansible fills
            it from ``ip -6 route get`` towards one public address, which any
            more specific route covering that address also answers.
        ula_prefix: ``NETWORK_ULA_PREFIX``.
        swarm: whether the deploy runs in Swarm mode.

    Returns:
        One message per defect; empty for ``legacy`` and for a ``standard``
        host that has a global ``ip6`` among its own addresses, an IPv6
        default route and a valid ULA prefix, outside Swarm mode.
    """
    try:
        if flavor(families) == "legacy":
            return []
    except ValueError as exc:
        return [str(exc)]
    errors: list[str] = []
    if not is_global_ip(ip6):
        errors.append(f"standard needs a global ip6, got {ip6!r}")
    elif not any(_same_address(ip6, own) for own in host_ipv6_addresses):
        errors.append(f"ip6 {ip6} is not an address of this host")
    if not any(
        line.split()[:1] == ["default"] for line in ipv6_default_routes.splitlines()
    ):
        errors.append("standard needs an IPv6 default route on this host")
    ula = ula_prefix_error(ula_prefix)
    if ula:
        errors.append(ula)
    if swarm:
        errors.append(
            "standard is refused in Swarm mode until the Swarm edge serves IPv6"
        )
    return errors
