"""Which role network carries an IPv6 /64 next to its IPv4 subnet.

A role network becomes dual-stack only when the flavor selects IPv6, the
deployment has a ULA prefix, the network holds an ``index``, its role is
``verified`` and every role that can attach to it as a consumer is
``verified`` as well, deployed or not.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.networks.attachments import _is_consumer
from utils.networks.audit import IPV6_KEY, STATE_VERIFIED
from utils.networks.plan import role_ipv6_network

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

STATE_PATH = f"networks.{IPV6_KEY}.state"
INDEX_PATH = "networks.local.index"


def _verified(
    application_id: str, lookup_config: Callable[[str, str, Any], Any]
) -> bool:
    return lookup_config(application_id, STATE_PATH, "") == STATE_VERIFIED


def _provided_entries(
    application_id: str,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        entry
        for entry in registry.values()
        if "canonical" not in entry
        and entry.get("role") == application_id
        and (entry.get("overlay") or {}).get("topology")
        and deployment_mode in (entry.get("overlay") or {}).get("modes", [])
    ]


def unverified_consumers(
    application_id: str,
    *,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
    application_ids: Iterable[str],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
) -> list[str]:
    """The roles that can attach to a provider's network without being verified.

    Args:
        application_id: the provider role.
        deployment_mode: compose or swarm; an overlay counts in its modes only.
        registry: service registry built from the merged applications.
        application_ids: every application of the payload.
        lookup_config: config value accessor.
        lookup_database: database value accessor.

    Returns:
        The consumer roles whose ``ipv6.state`` is not ``verified``, in the
        order of ``application_ids``; empty for a role that provides no
        network to others.
    """
    entries = _provided_entries(application_id, deployment_mode, registry)
    if not entries:
        return []
    return [
        consumer
        for consumer in application_ids
        if consumer != application_id
        and not _verified(consumer, lookup_config)
        and any(
            _is_consumer(entry, consumer, lookup_config, lookup_database)
            for entry in entries
        )
    ]


def role_subnet6(
    application_id: str,
    *,
    ipv6_active: bool,
    ula_prefix: str,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
    application_ids: Iterable[str],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
) -> str:
    """The IPv6 /64 a role network renders next to its IPv4 subnet.

    Args:
        application_id: the role whose ``networks.local`` is asked for.
        ipv6_active: whether ``NETWORK_IP_FAMILIES`` holds ``ipv6``.
        ula_prefix: the deployment's ``NETWORK_ULA_PREFIX``.
        deployment_mode: compose or swarm.
        registry: service registry built from the merged applications.
        application_ids: every application of the payload.
        lookup_config: config value accessor.
        lookup_database: database value accessor.

    Returns:
        The /64 of the role network's ``index`` in the role /52; empty while
        any condition of the module docstring fails.
    """
    if not (ipv6_active and ula_prefix):
        return ""
    index = lookup_config(application_id, INDEX_PATH, "")
    if index == "" or not _verified(application_id, lookup_config):
        return ""
    if unverified_consumers(
        application_id,
        deployment_mode=deployment_mode,
        registry=registry,
        application_ids=application_ids,
        lookup_config=lookup_config,
        lookup_database=lookup_database,
    ):
        return ""
    return role_ipv6_network(ula_prefix, index)
