from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from ansible.module_utils.parsing.convert_bool import boolean

from utils import PROJECT_ROOT
from utils.access.routes import ROUTES_KEY, route_class
from utils.access.variables import rendered
from utils.cache.yaml import load_yaml_any
from utils.meta.scan import ROLES_DIR
from utils.roles.mapping import ROLE_FILE_META_ROUTES

if TYPE_CHECKING:
    from pathlib import Path

EDGE_KEY = "ACCESS_EDGE_HOST"
APPLICATIONS_KEY = "applications"
SOURCES_KEY = "ACCESS_SOURCES"
CLASSES_KEY = "ACCESS_CLASSES"
ONION_KEY = "ACCESS_ONION_ENABLED"
DEFAULTS_FILE = PROJECT_ROOT / "group_vars" / "all" / "09_access.yml"


def edge_variables(
    variables: Mapping[str, Any], templar: Any = None
) -> Mapping[str, Any]:
    """
    Args:
        variables: the play host's variables.
        templar: the lookup's templar.

    Returns:
        The variables of ``ACCESS_EDGE_HOST``, or the play's own when it is the edge.
    """
    current = str(variables.get("inventory_hostname") or "")
    edge = str(rendered(templar, variables.get(EDGE_KEY)) or current)
    hostvars = variables.get("hostvars") or {}
    if edge != current and edge in hostvars:
        return hostvars[edge]
    return variables


def access_settings(variables: Any) -> dict[str, Any]:
    """
    Args:
        variables: a host's variables or a parsed host_vars file.
    """
    if not isinstance(variables, Mapping):
        return {}
    found = {
        key: variables[key] for key in (SOURCES_KEY, CLASSES_KEY) if variables.get(key)
    }
    routes = {
        str(role): config[ROUTES_KEY]
        for role, config in (variables.get(APPLICATIONS_KEY) or {}).items()
        if isinstance(config, Mapping) and config.get(ROUTES_KEY)
    }
    if routes:
        found[ROUTES_KEY] = routes
    return found


def merged(base: Any, override: Any) -> Any:
    """
    Args:
        base: the role's routes topic.
        override: the edge host's overrides of it.
    """
    if isinstance(base, Mapping) and isinstance(override, Mapping):
        return {
            **base,
            **{key: merged(base.get(key), value) for key, value in override.items()},
        }
    return override


def with_overrides(edge: Any, application_id: str, routes: Any) -> Any:
    """
    Args:
        edge: the host's variables.
        application_id: the role.
        routes: the role's routes topic.
    """
    overrides = access_settings(edge).get(ROUTES_KEY, {}).get(application_id)
    return merged(routes or {}, overrides) if overrides else routes


def edge_routes(
    variables: Mapping[str, Any], application_id: str, routes: Any, templar: Any = None
) -> Any:
    """
    Args:
        variables: the play host's variables.
        application_id: the role.
        routes: the routes the play host resolves for the role.
        templar: the lookup's templar.
    """
    edge = edge_variables(variables, templar)
    if edge is variables:
        return routes
    return with_overrides(edge, application_id, routes)


def edge_route_class(routes: Any, edge: Any, application_id: str, name: str) -> str:
    """
    Args:
        routes: the routes the play host resolves for the role.
        edge: ``hostvars[ACCESS_EDGE_HOST]``.
        application_id: the role.
        name: the route name under ``routes.paths``.
    """
    return route_class(with_overrides(edge, application_id, routes), name)


def role_routes(application_id: str, roles_dir: Path) -> dict[str, Any]:
    """
    Args:
        application_id: the role.
        roles_dir: the roles tree to read.
    """
    path = roles_dir / application_id / ROLE_FILE_META_ROUTES
    routes = load_yaml_any(str(path), default_if_missing={})
    return routes if isinstance(routes, dict) else {}


def differs(
    own: dict[str, Any], reference: dict[str, Any], defaults: dict[str, Any], key: str
) -> bool:
    """
    Args:
        own: the access settings of the host.
        reference: the access settings of the edge host.
        defaults: the shipped access settings.
        key: the access key.

    Returns:
        Whether a non-edge host's access key takes a value the edge does not;
        a route override counts by its effective value over the shipped routes.
    """
    if key != ROUTES_KEY:
        return own.get(key) not in (reference.get(key), defaults.get(key))
    mine, edges = own.get(key) or {}, reference.get(key) or {}
    return any(
        merged(role_routes(role, ROLES_DIR), mine.get(role) or {})
        != merged(role_routes(role, ROLES_DIR), edges.get(role) or {})
        for role in set(mine) | set(edges)
    )


def shadows(
    hosts: list[str], hostvars: Mapping[str, Any], edge: str, onion: bool
) -> list[str]:
    """
    Args:
        hosts: the play hosts.
        hostvars: the ``hostvars`` magic variable.
        edge: the edge host.
        onion: whether the inventory deploys ``svc-net-tor``.

    Returns:
        Every host-level access setting the edge host's would silently override.
    """
    defaults = access_settings(load_yaml_any(str(DEFAULTS_FILE)))
    reference = access_settings(hostvars.get(edge, {}))
    found = [
        f"{host}: {ONION_KEY}"
        for host in dict.fromkeys([*hosts, edge])
        if host in hostvars
        and boolean(hostvars[host].get(ONION_KEY, onion), strict=False) != onion
    ]
    for host in hosts:
        if host == edge or host not in hostvars:
            continue
        own = access_settings(hostvars[host])
        found.extend(
            f"{host}: {key}"
            for key in sorted(set(own) | set(reference))
            if differs(own, reference, defaults, key)
        )
    return found
