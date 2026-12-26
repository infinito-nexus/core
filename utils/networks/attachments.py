"""Attachment computation for the compose networks renderers.

Which provider overlays a role attaches to, and which proxy aliases the
default network harvests, derived from the service_registry. Kept apart from
the emitters in :mod:`utils.networks.render` so a change to the consumer rules
cannot be confused with a change to the YAML they produce.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.modes import KUBERNETES, SWARM
from utils.networks import STREAM_RELAY, _coerce_bool
from utils.networks.metrics import NATIVE_METRICS
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

UNPROVEN_STREAM_RELAY_MODES = frozenset({SWARM, KUBERNETES})


def _applies(modes: Iterable[str] | None, deployment_mode: str) -> bool:
    """
    Args:
        modes: the ``modes`` of an overlay.
        deployment_mode: compose, swarm or kubernetes.

    Returns:
        Whether the overlay applies. Kubernetes takes the entries of swarm:
        both reach a provider over its network, never over a port of the host.
    """
    wanted = SWARM if deployment_mode == KUBERNETES else deployment_mode
    return wanted in (modes or [])


def stream_relay_active(
    entry: dict[str, Any],
    deployment_mode: str,
    lookup_config: Callable[[str, str, Any], Any],
) -> bool:
    """Whether the reverse proxy relays the provider's streams in this mode.

    Args:
        entry: the provider's service_registry entry.
        deployment_mode: compose or swarm, after any per-role override.
        lookup_config: config value accessor.

    Returns:
        True when the provider's overlay declares ``stream_relay``, the
        reverse proxy's own overlay applies in ``deployment_mode`` (it runs on
        the host network everywhere else), and the provider's
        ``stream_relay.switch`` config path is true.

    Raises:
        ValueError: the provider declares ``stream_relay`` without a switch,
            or switches it on in one of ``UNPROVEN_STREAM_RELAY_MODES``. Every
            network lookup of the provider and the reverse proxy reaches this
            refusal, so no role of a deploy can render the relay before its
            live proof.
    """
    relay = (entry.get("overlay") or {}).get(STREAM_RELAY)
    if not relay:
        return False
    proxy_modes = lookup_config(
        REVERSE_PROXY_APPLICATION_ID, "networks.overlay.modes", []
    )
    if not _applies(proxy_modes, deployment_mode):
        return False
    role = entry.get("role") or ""
    switch = str(relay.get("switch") or "").strip()
    if not switch:
        raise ValueError(f"{role}: overlay.{STREAM_RELAY} needs a switch")
    active = _coerce_bool(lookup_config(role, switch, False))
    if active and deployment_mode in UNPROVEN_STREAM_RELAY_MODES:
        raise ValueError(
            f"{role}: {switch} is true on a {deployment_mode} deploy, and the "
            "stream relay through the reverse proxy is not proven there: see "
            "the requirement 'OpenLDAP LDAPS through openresty in swarm' under "
            f"docs/requirements/. Set {switch} to false for this deploy."
        )
    return active


def _stream_relay_attachment(
    entry: dict[str, Any],
    application_id: str,
    deployment_mode: str,
    lookup_config: Callable[[str, str, Any], Any],
) -> dict[str, Any] | None:
    is_provider = application_id == entry.get("role")
    if not is_provider and application_id != REVERSE_PROXY_APPLICATION_ID:
        return None
    if not stream_relay_active(entry, deployment_mode, lookup_config):
        return None
    return {
        "role": entry["role"],
        "network": f"{entry['entity_name']}-relay",
        "topology": STREAM_RELAY,
        "aliases": [entry["entity_name"]] if is_provider else [],
        "is_provider": is_provider,
    }


def _is_consumer(
    entry: dict[str, Any],
    application_id: str,
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
) -> bool:
    overlay = entry.get("overlay") or {}
    consumer = overlay.get("consumer") or {}
    declared = consumer.get("kind") or "services_flags"
    kinds = declared if isinstance(declared, list) else [declared]
    return any(
        _matches_kind(
            str(kind), entry, consumer, application_id, lookup_config, lookup_database
        )
        for kind in kinds
    )


def _matches_kind(
    kind: str,
    entry: dict[str, Any],
    consumer: dict[str, Any],
    application_id: str,
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
) -> bool:
    if kind == "database":
        if not _coerce_bool(lookup_database(application_id, "enabled")):
            return False
        if not _coerce_bool(lookup_database(application_id, "shared")):
            return False
        return lookup_database(application_id, "id") == entry.get("role")
    if kind == "services_flags":
        key = consumer.get("key") or entry.get("provides") or entry.get("entity_name")
        flags = consumer.get("flags") or ["enabled", "shared"]
        for flag in flags:
            if not _coerce_bool(
                lookup_config(application_id, f"services.{key}.{flag}", False)
            ):
                return False
        return True
    if kind == "mcp_client":
        if not _coerce_bool(lookup_config(application_id, "mcp.enabled", False)):
            return False
        if not _coerce_bool(lookup_config(application_id, "mcp.shared", False)):
            return False
        direction = str(
            lookup_config(application_id, "mcp.direction", "") or ""
        ).strip()
        if direction not in ("client", "both"):
            return False
        consumer_key = entity_name(application_id)
        if (
            lookup_config(application_id, f"services.{consumer_key}.mcp_consumer", None)
            is not True
        ):
            return False
        refusal = lookup_config(
            entry.get("role") or "", f"services.{consumer_key}.mcp_consumer", True
        )
        return refusal is not False
    if kind == "web_facing":
        return application_id.startswith(("web-app-", "web-svc-"))
    return False


def _compute_attachments(
    registry: dict[str, dict[str, Any]],
    application_id: str,
    deployment_mode: str,
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
    scraped: Iterable[str] = (),
) -> tuple[list[dict[str, Any]], list[str]]:
    attachments: list[dict[str, Any]] = []
    relays: list[dict[str, Any]] = []
    default_aliases: list[str] = []

    for entry in registry.values():
        if "canonical" in entry:
            continue
        overlay = entry.get("overlay")
        if not overlay:
            continue
        relay = _stream_relay_attachment(
            entry, application_id, deployment_mode, lookup_config
        )
        if relay:
            relays.append(relay)
        if not _applies(overlay.get("modes"), deployment_mode):
            continue

        is_provider = application_id == entry.get("role")
        topology = overlay.get("topology")

        if is_provider:
            if topology == "default_net":
                default_aliases.extend(overlay.get("aliases") or [])
                for peer in registry.values():
                    peer_overlay = peer.get("overlay")
                    if not peer_overlay:
                        continue
                    if not peer_overlay.get("proxy_resolvable"):
                        continue
                    if not _applies(peer_overlay.get("modes"), deployment_mode):
                        continue
                    if "canonical" in peer:
                        continue
                    if peer.get("role") == entry.get("role"):
                        continue
                    default_aliases.extend(
                        peer_overlay.get("proxy_aliases")
                        or peer_overlay.get("aliases")
                        or []
                    )
            elif topology:
                aliases = list(
                    overlay.get("aliases", [entry.get("entity_name")])
                    or [entry.get("entity_name")]
                )
                if overlay.get("collect_proxy_resolvable"):
                    for peer in registry.values():
                        peer_overlay = peer.get("overlay")
                        if not peer_overlay:
                            continue
                        if not peer_overlay.get("proxy_resolvable"):
                            continue
                        if not _applies(peer_overlay.get("modes"), deployment_mode):
                            continue
                        if "canonical" in peer:
                            continue
                        if peer.get("role") == entry.get("role"):
                            continue
                        aliases.extend(
                            peer_overlay.get("proxy_aliases")
                            or peer_overlay.get("aliases")
                            or []
                        )
                attachments.append(
                    {
                        "role": entry["role"],
                        "topology": topology,
                        "aliases": aliases,
                        "is_provider": True,
                    }
                )
            continue

        if not topology:
            continue
        if _is_consumer(entry, application_id, lookup_config, lookup_database):
            attachments.append(
                {
                    "role": entry["role"],
                    "topology": topology,
                    "aliases": [],
                    "is_provider": False,
                }
            )

    joined = {att["role"] for att in attachments}
    reads = [
        {
            "role": role,
            "topology": NATIVE_METRICS,
            "aliases": [],
            "is_provider": False,
        }
        for role in scraped
        if role not in joined
    ]
    return attachments + reads + relays, default_aliases


def compute_external_network_roles(
    *,
    application_id: str,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
    scraped: Iterable[str] = (),
) -> list[str]:
    """Provider role names whose overlay ``render_compose_networks`` emits as
    ``external: true`` for ``application_id``. Mirrors the attachment filter in
    :func:`utils.networks.render.render_compose_networks` (every attachment
    except a ``default_net`` the app provides itself). Used to pre-create those
    swarm overlays before ``docker stack deploy``: a consumer can reference a
    shared provider's network without that provider role having run in the same
    play, so the overlay would otherwise be missing at deploy time. ``scraped``
    are the roles whose metrics the application reads.
    """
    attachments, _ = _compute_attachments(
        registry,
        application_id,
        deployment_mode,
        lookup_config,
        lookup_database,
        scraped,
    )
    roles: list[str] = []
    for att in attachments:
        if att["is_provider"] and att["topology"] == "default_net":
            continue
        if att["topology"] == STREAM_RELAY:
            continue
        role = att["role"]
        if role not in roles:
            roles.append(role)
    return roles


def network_consumers(
    registry: dict[str, dict[str, Any]],
    application_id: str,
    deployment_mode: str,
    roles: Iterable[str],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
) -> list[str]:
    """
    Args:
        registry: service registry built from the merged applications.
        application_id: the role that provides a network.
        deployment_mode: compose, swarm or kubernetes.
        roles: the roles the inventory deploys.
        lookup_config: config value accessor.
        lookup_database: database value accessor.

    Returns:
        The roles that join the network ``application_id`` provides, sorted.
    """
    provided = [
        entry
        for entry in registry.values()
        if "canonical" not in entry
        and entry.get("role") == application_id
        and (entry.get("overlay") or {}).get("topology")
        and _applies(entry["overlay"].get("modes"), deployment_mode)
    ]
    return sorted(
        role
        for role in set(roles) - {application_id}
        if any(
            _is_consumer(entry, role, lookup_config, lookup_database)
            for entry in provided
        )
    )


def _suppress_default(
    application_id: str, lookup_database: Callable[[str, str], Any]
) -> bool:
    if not application_id.startswith(("svc-db-", "svc-ai-")):
        return False
    return not bool(lookup_database(application_id, "local"))


def _drops_default(
    application_id: str,
    attachments: list[dict[str, Any]],
    lookup_database: Callable[[str, str], Any],
) -> bool:
    """
    Args:
        application_id: role the compose file belongs to.
        attachments: what :func:`_compute_attachments` returns for it.
        lookup_database: database value accessor.

    Returns:
        Whether its compose file leaves ``default`` out; never for a role that
        joins no other network, whose start would otherwise fail with ``network
        <project>_default not found`` on the ``<entity>`` bridge.
    """
    return bool(attachments) and _suppress_default(application_id, lookup_database)


def _joins(
    att: dict[str, Any],
    own_network_only: bool,
    reverse_proxy: bool,
    roles_only: list[str] | None,
    roles_exclude: list[str] | None,
) -> bool:
    """Args:
        att: one attachment of :func:`_compute_attachments`.
        own_network_only, reverse_proxy, roles_only, roles_exclude: as in
            :func:`utils.networks.render.render_container_networks`.

    Returns:
        Whether the service joins the attachment's network.
    """
    if att["is_provider"] and att["topology"] == "default_net":
        return False
    if (
        own_network_only
        and not att["is_provider"]
        and not (reverse_proxy and att["role"] == REVERSE_PROXY_APPLICATION_ID)
    ):
        return False
    if roles_only is not None and att["role"] not in roles_only:
        return False
    return not (roles_exclude and att["role"] in roles_exclude)


def _own_shared_net_provider(
    attachments: list[dict[str, Any]],
    own_entity: str,
    entity_name: Callable[[str], str],
) -> bool:
    return any(
        att["is_provider"]
        and att["topology"] == "shared_net"
        and entity_name(att["role"]) == own_entity
        for att in attachments
    )


def _shared_network_key(
    attachments: list[dict[str, Any]],
    own_entity: str,
    entity_name: Callable[[str], str],
) -> str:
    if _own_shared_net_provider(attachments, own_entity, entity_name):
        return own_entity
    return "default"
