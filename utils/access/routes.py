from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

ROOT = "/"
ROUTES_KEY = "routes"
PATHS = "paths"
PORTS = "ports"
LOCATION = "location"
CLASS = "class"
ENABLED = "enabled"
VHOST = "vhost"
PATH_KEYS = (LOCATION, CLASS, ENABLED, VHOST)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def is_enabled(route: Mapping[str, Any]) -> bool:
    """
    Args:
        route: one entry of ``routes.paths``.
    """
    value = route.get(ENABLED, True)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "on", "1")
    return bool(value)


def vhost_routes(routes: Any, vhost: str | None) -> list[dict[str, str]]:
    """
    Args:
        routes: the role's ``routes`` topic.
        vhost: the ``server.vhosts`` key being rendered, or None.
    """
    served = []
    for name, route in _mapping(_mapping(routes).get(PATHS)).items():
        if not is_enabled(route):
            continue
        bound = route.get(VHOST)
        if bound not in (None, "") and bound != vhost:
            continue
        served.append({"name": name, LOCATION: route[LOCATION], CLASS: route[CLASS]})
    return served


def vhost_plan(
    routes: Any, vhost: str | None, any_classes: Collection[str], redirect: bool
) -> dict[str, Any]:
    """
    Args:
        routes: the role's ``routes`` topic.
        vhost: the ``server.vhosts`` key being rendered, or None.
        any_classes: the class names holding the source ``any``.
        redirect: whether the vhost only redirects.

    Returns:
        ``{"root": class, "locations": [{name, location, class}]}``. An empty
        class admits every address the server scope admits.
    """
    if redirect:
        return {"root": "", "locations": []}

    def guard(klass: str) -> str:
        return "" if klass in any_classes else klass

    served = vhost_routes(routes, vhost)
    root = next(
        (guard(route[CLASS]) for route in served if route[LOCATION].strip() == ROOT),
        "",
    )
    locations = [
        {**route, CLASS: guard(route[CLASS])}
        for route in served
        if route[LOCATION].strip() != ROOT and guard(route[CLASS]) != root
    ]
    return {"root": root, "locations": locations}


def route_class(routes: Any, name: str) -> str:
    """
    Args:
        routes: the role's ``routes`` topic.
        name: the route name under ``routes.paths``.
    """
    route = _mapping(_mapping(routes).get(PATHS)).get(name)
    if not isinstance(route, Mapping) or CLASS not in route:
        raise KeyError(f"routes.paths.{name} is not declared")
    return str(route[CLASS])


def port_classes(routes: Any) -> list[dict[str, str]]:
    """
    Args:
        routes: the role's ``routes`` topic.

    Returns:
        Every classed port as ``{service, port_key, class}``.
    """
    return [
        {"service": service, "port_key": port_key, CLASS: str(klass)}
        for service, ports in _mapping(_mapping(routes).get(PORTS)).items()
        for port_key, klass in _mapping(ports).items()
    ]


def override_keys(routes: Any) -> set[str]:
    """
    Args:
        routes: the role's default ``routes`` topic.
    """
    keys: set[str] = set()
    paths = _mapping(_mapping(routes).get(PATHS))
    ports = _mapping(_mapping(routes).get(PORTS))
    if paths:
        keys |= {ROUTES_KEY, f"{ROUTES_KEY}.{PATHS}"}
        for name in paths:
            keys |= {f"routes.{PATHS}.{name}", f"routes.{PATHS}.{name}.{CLASS}"}
    for service, port_keys in ports.items():
        keys |= {ROUTES_KEY, f"{ROUTES_KEY}.{PORTS}", f"{ROUTES_KEY}.{PORTS}.{service}"}
        keys |= {
            f"routes.{PORTS}.{service}.{port_key}" for port_key in _mapping(port_keys)
        }
    return keys


def role_route_errors(
    routes: Any, services: Any, known_classes: Any, role: str
) -> list[str]:
    """
    Args:
        routes: the parsed ``meta/routes.yml``.
        services: the parsed ``meta/services.yml``.
        known_classes: the class names a route may carry.
        role: the role name, for the messages.

    Returns:
        Every defect of the role's ``meta/routes.yml``.
    """
    if not isinstance(routes, Mapping):
        return [f"{role}: meta/routes.yml must be a mapping"]
    errors = [
        f"{role}: routes.{key} is not a routes key"
        for key in routes
        if key not in (PATHS, PORTS)
    ]
    for name, route in _mapping(routes.get(PATHS)).items():
        errors.extend(
            path_route_errors(f"{role}: routes.paths.{name}", route, known_classes)
        )
    errors.extend(port_route_errors(routes, services, known_classes, role))
    return errors


def path_route_errors(where: str, route: Any, known_classes: Any) -> list[str]:
    """
    Args:
        where: the route's location in the messages.
        route: one entry of ``routes.paths``.
        known_classes: the class names a route may carry.

    Returns:
        Every defect of the route.
    """
    if not isinstance(route, Mapping):
        return [f"{where} must be a mapping"]
    errors = [f"{where} lacks {key}" for key in (LOCATION, CLASS) if not route.get(key)]
    errors.extend(
        f"{where}.{key} is not a route key" for key in route if key not in PATH_KEYS
    )
    if route.get(CLASS) and route[CLASS] not in known_classes:
        errors.append(f"{where}.class names the unknown class {route[CLASS]!r}")
    return errors


def port_route_errors(
    routes: Mapping[str, Any], services: Any, known_classes: Any, role: str
) -> list[str]:
    """
    Args:
        routes: the parsed ``meta/routes.yml``.
        services: the parsed ``meta/services.yml``.
        known_classes: the class names a port may carry.
        role: the role name, for the messages.

    Returns:
        Every defect of the classed ports.
    """
    errors: list[str] = []
    for entry in port_classes(routes):
        where = f"{role}: routes.ports.{entry['service']}.{entry['port_key']}"
        local = _mapping(
            _mapping(
                _mapping(_mapping(services).get(entry["service"])).get("ports")
            ).get("local")
        )
        if entry["port_key"] not in local:
            errors.append(
                f"{where} names no services.{entry['service']}.ports.local key"
            )
        if entry[CLASS] not in known_classes:
            errors.append(f"{where} names the unknown class {entry[CLASS]!r}")
    return errors
