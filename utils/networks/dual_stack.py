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

from utils.cache.yaml import dump_yaml_str, load_yaml_str
from utils.networks.attachments import _coerce_bool
from utils.networks.audit import IPV6_KEY, STATE_VERIFIED
from utils.networks.plan import role_ipv6_network
from utils.networks.sysctl import ENDPOINT_IPV6_OFF, IPV6_OFF_SYSCTL

if TYPE_CHECKING:
    from collections.abc import Callable

STATE_PATH = f"networks.{IPV6_KEY}.state"
INDEX_PATH = "networks.local.index"
FORCE_BRIDGE_PATH = "networks.local.force_bridge"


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


def with_ipv6_off(
    lines: list[str],
    application_id: str,
    joined: dict[str, str],
    deployment_mode: str,
    subnet6_of: Callable[[str, str], str] | None,
    lookup_config: Callable[[str, str, Any], Any],
    ipv6: bool,
) -> str:
    """
    Args:
        lines: the service's ``networks:`` block.
        application_id: the role whose service is rendered.
        joined: the networks the service joins, each with its role.
        deployment_mode: compose or swarm.
        subnet6_of: what :func:`role_subnet6` returns for a role and a
            deployment mode, or None.
        lookup_config: config value accessor.
        ipv6: False keeps the service's IPv6 off on a dual-stack network even
            in a ``verified`` role.

    Returns:
        The block, starting with a newline. Where the service joins a
        dual-stack network and its role is not ``verified`` or ``ipv6`` is
        False, ``IPV6_OFF_SYSCTL`` precedes it, and each dual-stack network
        carries ``ENDPOINT_IPV6_OFF``: gVisor ignores the container's sysctl,
        while Docker applies the endpoint's itself.
    """
    rendered = "\n" + "\n".join(lines)
    if subnet6_of is None or (ipv6 and _verified(application_id, lookup_config)):
        return rendered
    dual_stack = [
        network for network, role in joined.items() if subnet6_of(role, deployment_mode)
    ]
    if not dual_stack:
        return rendered
    block = load_yaml_str(rendered)
    for network in dual_stack:
        block["networks"][network] = {
            **(block["networks"][network] or {}),
            "driver_opts": dict(ENDPOINT_IPV6_OFF),
        }
    off = {"sysctls": {IPV6_OFF_SYSCTL: "1"}, **block}
    return "\n" + dump_yaml_str(off).rstrip("\n")
