"""How a role names the pods of a service, for the wrapper and for a URL."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import dns_label
from utils.modes import KUBERNETES
from utils.roles.db.kubernetes import service_host
from utils.roles.entity.name import entity_name
from utils.templating.vars import resolve_var

if TYPE_CHECKING:
    from collections.abc import Mapping


def forced_mode(variables: Mapping[str, Any], templar: Any, role: str) -> str:
    """
    Args:
        variables: the variables of the play.
        templar: the plugin's templar, or None.
        role: the role whose service is named.

    Returns:
        The mode ``compose_mode_force`` puts the containers of the role into,
        or ``""``. Trip-wire: the variable of a role stays in scope while its
        vhost renders locations of other roles, such as ``/logout`` of
        web-svc-logout, and it counts for none of them.
    """
    forced, scope = (
        str(resolve_var(templar, variables.get(name)) or "").strip()
        for name in ("compose_mode_force", "application_id")
    )
    return forced if scope in ("", role) else ""


def in_pods(variables: Mapping[str, Any], templar: Any, role: str) -> bool:
    """
    Args:
        variables: the variables of the play.
        templar: the plugin's templar, or None.
        role: the role whose service is named.

    Returns:
        Whether the service runs in pods, and not beside the cluster by the
        ``compose_mode_force`` of its role.
    """
    mode = str(resolve_var(templar, variables.get("DEPLOYMENT_MODE")) or "").strip()
    return mode == KUBERNETES and forced_mode(variables, templar, role) in (
        "",
        KUBERNETES,
    )


def service_of(role: str, key: str, services: Mapping[str, Any]) -> str:
    """
    Args:
        role: the role id.
        key: a key of its services, or ``application`` for the main one.
        services: the services its meta declares.

    Returns:
        The key the service is declared by.
    """
    return key if key in services else entity_name(role)


def pod_host(role: str, service: str) -> str:
    """
    Args:
        role: the role id, which is also the namespace of its pods.
        service: the service as the Compose file of the role names it.

    Returns:
        ``<service>.<role>.svc``, the name its pods are reached by. The
        ``container`` wrapper takes it as a target too.

    Raises:
        RenderError: the service makes no DNS label.
    """
    return service_host(dns_label(service, role), role)


def pod_target(role: str, service: str) -> str:
    """
    Args:
        role: the role id, which is also the namespace of its pods.
        service: the service as the Compose file of the role names it.

    Returns:
        ``<role>/<service>``, with the service named as its workload is.

    Raises:
        RenderError: the service makes no DNS label.
    """
    return f"{role}/{dns_label(service, role)}"
