from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.access.classes import (
    CLASS_NAME,
    DEFAULT_CLASSES,
    AccessError,
    check_name,
    operator_sources,
)
from utils.access.edge import role_routes
from utils.access.routes import CLASS, PATHS, PORTS
from utils.access.sources import BUILTIN_SOURCES, DOCKER, TOR, builtin_sources
from utils.cache.yaml import load_yaml_any
from utils.meta.port_bands import NETWORKS_FILE
from utils.roles.mapping import ROLE_FILE_META_ROUTES

from .model import AccessRefusedError, AccessState

if TYPE_CHECKING:
    from pathlib import Path


def _known_sources(state: AccessState) -> set[str]:
    return set(BUILTIN_SOURCES) | set(state.sources)


def _route_classes(state: AccessState, roles_dir: Path) -> dict[str, set[str]]:
    """
    Args:
        state: the access state.
        roles_dir: the roles tree whose ``meta/routes.yml`` declare defaults.

    Returns:
        Every class a route names, mapped to the routes naming it.
    """
    named: dict[str, set[str]] = {}
    for routes_file in sorted(roles_dir.glob(f"*/{ROLE_FILE_META_ROUTES}")):
        role = routes_file.parent.parent.name
        _name_shipped_classes(named, state, role, role_routes(role, roles_dir))
    _name_override_classes(named, state)
    return named


def _name_shipped_classes(
    named: dict[str, set[str]], state: AccessState, role: str, routes: dict[str, Any]
) -> None:
    """
    Args:
        named: every class mapped to the routes naming it, extended in place.
        state: the access state, whose overrides win over the shipped class.
        role: the role shipping the routes.
        routes: the role's ``meta/routes.yml``.
    """
    for name, route in (routes.get(PATHS) or {}).items():
        klass = state.routes.get(role, {}).get(name, route.get(CLASS))
        named.setdefault(str(klass), set()).add(f"{role}.{name}")
    for service, ports in (routes.get(PORTS) or {}).items():
        for port_key, shipped in (ports or {}).items():
            klass = state.ports.get(role, {}).get(service, {}).get(port_key, shipped)
            named.setdefault(str(klass), set()).add(f"{role}.{service}.{port_key}")


def _name_override_classes(named: dict[str, set[str]], state: AccessState) -> None:
    """
    Args:
        named: every class mapped to the routes naming it, extended in place.
        state: the access state whose route and port overrides are added.
    """
    for role, overrides in state.routes.items():
        for name, klass in overrides.items():
            named.setdefault(klass, set()).add(f"{role}.{name}")
    for role, services in state.ports.items():
        for service, keys in services.items():
            for port_key, klass in keys.items():
                named.setdefault(klass, set()).add(f"{role}.{service}.{port_key}")


def add_source(state: AccessState, name: str, cidrs: list[str]) -> AccessState:
    """
    Args:
        state: the access state.
        name: the source name.
        cidrs: its CIDRs.
    """
    try:
        validated = operator_sources({name: list(cidrs)})
    except AccessError as exc:
        raise AccessRefusedError(str(exc)) from exc
    changed = state.copy()
    changed.sources[name] = validated[name]
    return changed


def remove_source(state: AccessState, name: str) -> AccessState:
    """
    Args:
        state: the access state.
        name: the source name.
    """
    if name in BUILTIN_SOURCES:
        raise AccessRefusedError(f"'{name}' is a built-in source")
    if name not in state.sources:
        raise AccessRefusedError(f"unknown source {name!r}")
    holders = sorted(
        klass for klass, members in state.classes.items() if name in members
    )
    if holders:
        raise AccessRefusedError(
            f"source {name!r} is still named by class(es) {', '.join(holders)}"
        )
    changed = state.copy()
    del changed.sources[name]
    return changed


def add_to_class(state: AccessState, klass: str, source: str) -> AccessState:
    """
    Args:
        state: the access state.
        klass: the class name.
        source: the source name.
    """
    try:
        check_name(f"ACCESS_CLASSES.{klass}", klass, CLASS_NAME, "class")
    except AccessError as exc:
        raise AccessRefusedError(str(exc)) from exc
    if source not in _known_sources(state):
        raise AccessRefusedError(f"unknown source {source!r}")
    changed = state.copy()
    admitted = changed.classes.setdefault(klass, [])
    if source not in admitted:
        admitted.append(source)
    return changed


def remove_from_class(
    state: AccessState, klass: str, source: str, roles_dir: Path
) -> AccessState:
    """
    Args:
        state: the access state.
        klass: the class name.
        source: the source name.
        roles_dir: the roles tree whose routes may name the class.
    """
    if source not in state.classes.get(klass, []):
        raise AccessRefusedError(f"class {klass!r} does not name source {source!r}")
    changed = state.copy()
    changed.classes[klass].remove(source)
    if changed.classes[klass]:
        return changed
    if klass in DEFAULT_CLASSES:
        raise AccessRefusedError(
            f"class {klass!r} is a default class and may not become empty"
        )
    holders = sorted(_route_classes(state, roles_dir).get(klass, set()))
    if holders:
        raise AccessRefusedError(
            f"class {klass!r} is still named by route(s) {', '.join(holders)}"
        )
    del changed.classes[klass]
    return changed


def set_route(
    state: AccessState, role: str, name: str, klass: str, roles_dir: Path
) -> AccessState:
    """
    Args:
        state: the access state.
        role: the role declaring the route.
        name: the route name under ``routes.paths``.
        klass: the class the route demands.
        roles_dir: the roles tree whose ``meta/routes.yml`` declare routes.
    """
    if not (roles_dir / role).is_dir():
        raise AccessRefusedError(f"unknown role {role!r}")
    if name not in (role_routes(role, roles_dir).get(PATHS) or {}):
        raise AccessRefusedError(f"{role} declares no route {name!r}")
    if klass not in state.classes:
        raise AccessRefusedError(f"unknown class {klass!r}")
    if state.inherited_applications:
        raise AccessRefusedError(
            f"{', '.join(state.inherited_applications)}: applications is set "
            "outside <host>.yml under --host-vars-dir (group_vars, inventory vars "
            "or a host_vars/<host>/ directory), and an applications key written "
            "into <host>.yml would replace it whole; move that applications "
            "mapping into <host>.yml first"
        )
    changed = state.copy()
    changed.routes.setdefault(role, {})[name] = klass
    return changed


def static_sources(state: AccessState) -> dict[str, list[str]]:
    """
    Args:
        state: the access state.

    Returns:
        Every source with the CIDRs the inventory alone determines.
    """
    networks = load_yaml_any(str(NETWORKS_FILE))
    builtin = builtin_sources(
        mesh_ranges=[networks["NETWORK_MESH_POOL"]],
        private_cidrs=networks["NETWORK_PRIVATE_CIDRS"],
        role_subnets=[],
        docker_address_pools=networks["NETWORK_DOCKER_ADDRESS_POOLS"],
        live_subnets=[],
    )
    return {**builtin, **state.sources}


def show_lines(state: AccessState, role: str | None, roles_dir: Path) -> list[str]:
    """
    Args:
        state: the access state.
        role: only the routes of this role, or every role when None.
        roles_dir: the roles tree whose ``meta/routes.yml`` declare routes.
    """
    sources = static_sources(state)
    lines = []
    for klass, members in state.classes.items():
        cidrs = [cidr for member in members for cidr in sources.get(member, [])]
        suffix = (" (+ docker read at deploy)" if DOCKER in members else "") + (
            " (+ onion listener)" if TOR in members else ""
        )
        lines.append(
            f"class {klass}: {', '.join(members)} -> {', '.join(cidrs) or '-'}{suffix}"
        )
    lines.extend(
        f"route {row['role']} {row['name']}: {row['location']} -> {row['class']}"
        for row in effective_routes(state, role, roles_dir)
    )
    return lines


def effective_routes(
    state: AccessState, role: str | None, roles_dir: Path
) -> list[dict[str, Any]]:
    """
    Args:
        state: the access state.
        role: only this role, or every role when None.
        roles_dir: the roles tree whose ``meta/routes.yml`` declare routes.
    """
    rows = []
    for routes_file in sorted(roles_dir.glob(f"*/{ROLE_FILE_META_ROUTES}")):
        owner = routes_file.parent.parent.name
        if role and owner != role:
            continue
        for name, route in (role_routes(owner, roles_dir).get(PATHS) or {}).items():
            rows.append(
                {
                    "role": owner,
                    "name": name,
                    "location": route.get("location"),
                    "class": state.routes.get(owner, {}).get(name, route.get(CLASS)),
                }
            )
    return rows
