"""Check the IP family switch of a host against its facts."""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING

from utils.networks.address import is_global_ip
from utils.networks.ula import is_local_ula, ula_prefix_error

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


def _ip6_error(ip6: str, nested: bool) -> str:
    if is_global_ip(ip6) or (nested and is_local_ula(ip6)):
        return ""
    if nested:
        return f"standard needs a global or, in nested Docker, a ULA ip6, got {ip6!r}"
    return f"standard needs a global ip6, got {ip6!r}"


def _inside(ip6: str, prefix: str) -> bool:
    return ipaddress.ip_address(ip6) in ipaddress.ip_network(prefix)


def family_errors(
    families: Sequence[str],
    ip6: str,
    host_ipv6_addresses: Sequence[str],
    ipv6_default_routes: str,
    ula_prefix: str,
    edge: bool,
    nested: bool,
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
        edge: ``IS_STACK_HOST``, whether the host can run the edge that
            serves ``ip6``: every compose host and every Swarm manager. A
            Swarm worker names the edge with ``ip6`` as it does with ``ip4``,
            so only an edge host must hold it.
        nested: ``DOCKER_IN_CONTAINER``. A nested host may hold a ULA
            ``ip6`` outside ``ula_prefix`` instead of a global one, because
            the development and CI stack has no IPv6 uplink.

    Returns:
        One message per defect; empty for ``legacy`` and for a ``standard``
        host that has a global ``ip6`` (or, nested, a ULA one), among its own
        addresses when it is an edge host, an IPv6 default route and a valid
        ULA prefix.
    """
    try:
        if flavor(families) == "legacy":
            return []
    except ValueError as exc:
        return [str(exc)]
    errors: list[str] = []
    ip6_error = _ip6_error(ip6, nested)
    if ip6_error:
        errors.append(ip6_error)
    elif edge and not any(_same_address(ip6, own) for own in host_ipv6_addresses):
        errors.append(f"ip6 {ip6} is not an address of this host")
    if not any(
        line.split()[:1] == ["default"] for line in ipv6_default_routes.splitlines()
    ):
        errors.append("standard needs an IPv6 default route on this host")
    ula = ula_prefix_error(ula_prefix)
    if ula:
        errors.append(ula)
    elif not ip6_error and _inside(ip6, ula_prefix):
        errors.append(
            f"ip6 {ip6} lies inside NETWORK_ULA_PREFIX {ula_prefix}, "
            "which the role networks are carved from"
        )
    return errors
