from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.design.cosmos import cosmos_provider, switched_provider
from utils.domains.primary_domain import get_domain
from utils.tls.common import resolve_enabled

if TYPE_CHECKING:
    from collections.abc import Mapping

    from utils.tls.aligned import RenderedPage

HORIZON = "horizon"
WEATHER = "weather"
COMPANIONS = (HORIZON, WEATHER)
SECURE = "https"


def companion_roles(
    applications: Mapping[str, Any],
    application_id: str,
    registry: Mapping[str, Any],
) -> dict[str, str]:
    """
    Args:
        applications: the applications map of the play.
        application_id: the designed role being rendered.
        registry: the service registry of the roles directory.

    Returns:
        ``{service key: role}`` of every companion that stands behind
        ``application_id``. A companion follows the switches of the sky: none
        stands behind a role without an active ``cosmos`` provider, and its own
        ``services.<key>.enabled`` is read from the design role and
        ``application_id`` the way the one of ``cosmos`` is. No role is its
        own companion: the page of a library loads that library itself.
    """
    if not cosmos_provider(applications, application_id, registry):
        return {}
    roles = {
        key: switched_provider(applications, application_id, registry, key)
        for key in COMPANIONS
    }
    return {key: role for key, role in roles.items() if role and role != application_id}


def companions(
    page: RenderedPage,
    registry: Mapping[str, Any],
    domain_primary: str,
) -> dict[str, dict[str, str]]:
    """
    Args:
        page: the page of the designed role being rendered.
        registry: the service registry of the roles directory.
        domain_primary: the node's ``DOMAIN_PRIMARY``.

    Returns:
        ``{service key: {"role": role, "origin": origin}}`` of every companion
        the page can reach. Both services answer only pages the node serves
        over HTTPS on ``domain_primary`` or below it, so every other page gets
        an empty map.
    """
    roles = companion_roles(page.applications, page.application_id, registry)
    if not roles:
        return {}
    host = page.vhost or get_domain(page.domains, page.application_id)
    if host != domain_primary and not host.endswith(f".{domain_primary}"):
        return {}
    if not resolve_enabled(
        page.applications[page.application_id],
        page.protocol == SECURE,
        primary_domain=host,
    ):
        return {}
    origins = {key: page.url_of(role) for key, role in roles.items()}
    return {
        key: {"role": roles[key], "origin": origin}
        for key, origin in origins.items()
        if origin.startswith(f"{SECURE}://")
    }
