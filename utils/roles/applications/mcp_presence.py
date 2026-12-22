from __future__ import annotations

from typing import Any

from utils.roles.applications.mcp import (
    admits_mcp_consumer,
    declared_mcp_consumers,
    derive_allowed_consumers,
)


def derive_mcp_presence(applications: dict[str, Any]) -> dict[str, Any]:
    """Materialise every ``mcp`` topic's enable state from its declared peers.

    Args:
        applications: ``{application_id: config}``, mutated in place.

    Returns:
        The same mapping.

    A surface is reachable only while a peer that uses it is deployed, so both
    keys resolve to the ``in group_names`` form the rest of the tree uses, and
    to ``False`` when a role has no peer at all. An explicitly configured
    ``enabled``/``shared`` always wins, so config stays the override channel.
    Keying on peer PRESENCE rather than on a peer's own value is required: a
    re-entrant read under ``_RENDER_GUARD`` returns the unrendered dict.

    The resolved block replaces the mapping rather than being written into it.
    ``_build_role_base_config`` parks the YAML cache's own object under ``mcp``,
    so an in-place write would inject these keys into every later raw read of
    ``meta/mcp.yml``.
    """
    blocks = _mcp_blocks(applications)
    services_by_role = _services_by_role(applications)
    consumers = declared_mcp_consumers(services_by_role)
    for role_id, block in blocks.items():
        peers: set[str] = set()
        if _serves(block):
            peers |= set(derive_allowed_consumers(role_id, services_by_role, consumers))
        if _consumes(block) and role_id in consumers:
            peers |= _servers_admitting(role_id, blocks, services_by_role)
        value = _presence(peers)
        resolved = dict(block)
        resolved.setdefault("enabled", value)
        resolved.setdefault("shared", value)
        applications[role_id]["mcp"] = resolved
    return applications


def _mcp_blocks(applications: dict[str, Any]) -> dict[str, dict]:
    return {
        role_id: config["mcp"]
        for role_id, config in applications.items()
        if isinstance(config, dict) and isinstance(config.get("mcp"), dict)
    }


def _services_by_role(applications: dict[str, Any]) -> dict[str, Any]:
    return {
        role_id: config.get("services")
        for role_id, config in applications.items()
        if isinstance(config, dict)
    }


def _direction(block: dict) -> str:
    return str(block.get("direction") or "").lower()


def _serves(block: dict) -> bool:
    return _direction(block) in ("server", "both")


def _consumes(block: dict) -> bool:
    return _direction(block) in ("client", "both")


def _servers_admitting(
    role_id: str, blocks: dict[str, dict], services_by_role: dict[str, Any]
) -> set[str]:
    return {
        peer
        for peer, peer_block in blocks.items()
        if peer != role_id
        and _serves(peer_block)
        and admits_mcp_consumer(services_by_role.get(peer), role_id)
    }


def _presence(peers: set[str]) -> Any:
    if not peers:
        return False
    return "{{ " + " or ".join(f"'{p}' in group_names" for p in sorted(peers)) + " }}"
