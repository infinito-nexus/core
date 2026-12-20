"""Which role network carries an IPv6 /64 next to its IPv4 subnet, and which
container keeps IPv6 off.

A role network becomes dual-stack only when the flavor selects IPv6, the
deployment has a ULA prefix, the network holds an ``index``, it is no Swarm
overlay and its role is ``verified``. A container of a role that is not
``verified`` keeps IPv6 off on every network it joins, so its consumers'
states never hold a provider's network back.

Swarm overlays stay IPv4: the Swarm allocator requests an IPv6 overlay subnet
from the IPv4 address space and the network never allocates
(https://github.com/moby/moby/issues/52469).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.networks.attachments import _coerce_bool
from utils.networks.audit import IPV6_KEY, STATE_VERIFIED
from utils.networks.plan import role_ipv6_network

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

STATE_PATH = f"networks.{IPV6_KEY}.state"
INDEX_PATH = "networks.local.index"
FORCE_BRIDGE_PATH = "networks.local.force_bridge"
IPV6_OFF_SYSCTL = "net.ipv6.conf.all.disable_ipv6"


def _verified(
    application_id: str, lookup_config: Callable[[str, str, Any], Any]
) -> bool:
    return lookup_config(application_id, STATE_PATH, "") == STATE_VERIFIED


def _swarm_overlay(
    application_id: str,
    deployment_mode: str,
    lookup_config: Callable[[str, str, Any], Any],
) -> bool:
    return deployment_mode == "swarm" and not _coerce_bool(
        lookup_config(application_id, FORCE_BRIDGE_PATH, False)
    )


def role_subnet6(
    application_id: str,
    *,
    ipv6_active: bool,
    ula_prefix: str,
    deployment_mode: str,
    lookup_config: Callable[[str, str, Any], Any],
) -> str:
    """The IPv6 /64 a role network renders next to its IPv4 subnet.

    Args:
        application_id: the role whose ``networks.local`` is asked for.
        ipv6_active: whether ``NETWORK_IP_FAMILIES`` holds ``ipv6``.
        ula_prefix: the deployment's ``NETWORK_ULA_PREFIX``.
        deployment_mode: compose or swarm.
        lookup_config: config value accessor.

    Returns:
        The /64 of the role network's ``index`` in the role /52; empty while
        any condition of the module docstring fails.
    """
    if not (ipv6_active and ula_prefix):
        return ""
    if _swarm_overlay(application_id, deployment_mode, lookup_config):
        return ""
    index = lookup_config(application_id, INDEX_PATH, "")
    if index == "" or not _verified(application_id, lookup_config):
        return ""
    return role_ipv6_network(ula_prefix, index)


def ipv6_off(
    application_id: str,
    joined: Iterable[str],
    *,
    subnet6_of: Callable[[str], str],
    lookup_config: Callable[[str, str, Any], Any],
) -> bool:
    """Whether a container must run with ``IPV6_OFF_SYSCTL`` set.

    Args:
        application_id: the role the container belongs to.
        joined: the roles whose networks the container joins.
        subnet6_of: what :func:`role_subnet6` returns for a role, in the
            container's deployment mode.
        lookup_config: config value accessor.

    Returns:
        True when the role is not ``verified`` and a joined network is
        dual-stack.
    """
    if _verified(application_id, lookup_config):
        return False
    return any(subnet6_of(role) for role in joined)


def ipv6_off_lines(
    application_id: str,
    joined: list[str],
    deployment_mode: str,
    subnet6_of: Callable[[str, str], str] | None,
    lookup_config: Callable[[str, str, Any], Any],
    ipv6: bool,
) -> list[str]:
    """
    Args:
        application_id: the role whose service is rendered.
        joined: the roles whose networks the service joins.
        deployment_mode: compose or swarm.
        subnet6_of: what :func:`role_subnet6` returns for a role and a
            deployment mode, or None.
        lookup_config: config value accessor.
        ipv6: False keeps the service's IPv6 off on a dual-stack network even
            in a ``verified`` role.

    Returns:
        The ``sysctls:`` block that keeps the service's IPv6 off where
        :func:`ipv6_off` or ``ipv6`` asks for it, else none.
    """
    if subnet6_of is None:
        return []

    def subnet6(role: str) -> str:
        return subnet6_of(role, deployment_mode)

    if ipv6:
        off = ipv6_off(
            application_id, joined, subnet6_of=subnet6, lookup_config=lookup_config
        )
    else:
        off = any(subnet6(role) for role in joined)
    return ["sysctls:", f'  {IPV6_OFF_SYSCTL}: "1"'] if off else []
