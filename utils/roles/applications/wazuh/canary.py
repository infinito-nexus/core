from __future__ import annotations

from typing import Any


def local_http_port(application: dict[str, Any], entity: str) -> Any:
    """
    Args:
        application: the role's merged application config.
        entity: the role's entity name.

    Returns:
        ``services.<entity>.ports.local.http``, None when the role publishes
        no local HTTP port.
    """
    node: Any = application
    for key in ("services", entity, "ports", "local", "http"):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def http_canary(canary: Any, application: dict[str, Any], entity: str) -> bool:
    """
    Args:
        canary: the role's ``services.wazuh.canary``, None when unset; only
            ``false`` is meaningful, it switches the canary off.
        application: the role's merged application config.
        entity: the role's entity name.

    Returns:
        Whether the HTTP canary covers the opted-in role: it publishes
        ``services.<entity>.ports.local.http`` and does not set ``canary: false``.
    """
    return canary is not False and local_http_port(application, entity) is not None
