"""Where a central engine is reached on kubernetes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.roles.applications.config import get

if TYPE_CHECKING:
    from collections.abc import Mapping


def service_host(service: str, role: str) -> str:
    """
    Args:
        service: the name of a Service.
        role: the role id, which is also its namespace.

    Returns:
        The name pods of every namespace reach the Service by.
    """
    return f"{service}.{role}.svc"


def write_host(applications: Mapping[str, Any], role: str, engine: str) -> str:
    """
    Args:
        applications: the merged applications payload.
        role: the engine's role id.
        engine: the engine's service key.

    Returns:
        The host of the Service that follows the engine's primary.

    Raises:
        ValueError: the role names no such Service.
    """
    path = f"services.{engine}.modes.kubernetes.write_service"
    service = get(applications, role, path, strict=False, default="")
    if not service:
        raise ValueError(f"{role} declares no {path} in its meta")
    return service_host(str(service), role)
