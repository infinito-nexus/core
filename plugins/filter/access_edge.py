from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from utils.access.edge import access_settings, edge_route_class, merged, shadows
from utils.access.routes import ROUTES_KEY


def access_shadows(
    hosts: list[str], hostvars: Mapping[str, Any], edge: str, onion: bool
) -> list[str]:
    """
    Args:
        hosts: the play hosts.
        hostvars: the ``hostvars`` magic variable.
        edge: ``ACCESS_EDGE_HOST``.
        onion: whether the inventory deploys ``svc-net-tor``.
    """
    return shadows(list(hosts), hostvars, str(edge), bool(onion))


def access_edge_routes(
    applications: Mapping[str, Any], edge_vars: Mapping[str, Any]
) -> dict[str, Any]:
    """
    Args:
        applications: ``lookup('applications')`` of the play host.
        edge_vars: ``hostvars[ACCESS_EDGE_HOST]``.
    """
    overrides = access_settings(edge_vars).get(ROUTES_KEY, {})
    return {
        app: (
            {**config, ROUTES_KEY: merged(config.get(ROUTES_KEY) or {}, overrides[app])}
            if app in overrides and isinstance(config, Mapping)
            else config
        )
        for app, config in applications.items()
    }


def access_edge_route_class(
    routes: Any, edge_vars: Mapping[str, Any], application_id: str, name: str
) -> str:
    """
    Args:
        routes: ``lookup('config', application_id, 'routes')`` of the play host.
        edge_vars: ``hostvars[ACCESS_EDGE_HOST]``.
        application_id: the role.
        name: the route name under ``routes.paths``.
    """
    return edge_route_class(routes, edge_vars, str(application_id), str(name))


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "access_shadows": access_shadows,
            "access_edge_routes": access_edge_routes,
            "access_edge_route_class": access_edge_route_class,
        }
