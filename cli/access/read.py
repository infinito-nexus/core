from __future__ import annotations

import dataclasses
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.inventory.manager import InventoryManager
from ansible.parsing.dataloader import DataLoader as VarsFileLoader
from ansible.vars.manager import VariableManager

from cli.administration.inventory.ruamel_io import load_document
from utils.access.edge import (
    APPLICATIONS_KEY,
    CLASSES_KEY,
    SOURCES_KEY,
    access_settings,
)
from utils.access.routes import CLASS, PATHS, PORTS, ROUTES_KEY

from .files import refuse_foreign_files, refuse_symlinks
from .model import AccessRefusedError, AccessState, default_classes


def load_inventory(inventories: list[Path]) -> tuple[InventoryManager, VariableManager]:
    """
    Args:
        inventories: the inventory sources; the first one's directory stands in
            for the playbook directory.

    Raises:
        AccessRefusedError: when Ansible cannot parse an inventory source.
    """
    loader = VarsFileLoader()
    if inventories:
        loader.set_basedir(str(inventories[0].parent))
    try:
        inventory = InventoryManager(
            loader=loader, sources=[str(path) for path in inventories]
        )
    except AnsibleError as error:
        raise AccessRefusedError(
            f"the inventory cannot be read: {error.message}"
        ) from error
    return inventory, VariableManager(loader=loader, inventory=inventory)


def host_vars_dirs(inventories: list[Path]) -> list[Path]:
    """
    Args:
        inventories: the inventory sources as absolute, unresolved paths.

    Returns:
        The host_vars directory Ansible reads per source: beside a file
        source's own link, never its target, with the directory itself resolved.
    """
    return [
        Path(os.path.realpath(path if path.is_dir() else path.parent)) / "host_vars"
        for path in inventories
    ]


def edge_hosts(
    loaded: tuple[InventoryManager, VariableManager], group: str
) -> list[str]:
    """
    Args:
        loaded: the result of ``load_inventory``.
        group: the group name.
    """
    return list(loaded[0].get_groups_dict().get(group, []))


def effective_vars(
    loaded: tuple[InventoryManager, VariableManager], hosts: list[str]
) -> dict[str, Mapping[str, Any]]:
    """
    Args:
        loaded: the result of ``load_inventory``.
        hosts: the edge hosts.

    Raises:
        AccessRefusedError: when a vars file cannot be read, for example a
            vault-encrypted one without its secret.
    """
    inventory, manager = loaded
    try:
        return {
            host: manager.get_vars(
                host=inventory.get_host(host), include_hostvars=False
            )
            for host in hosts
        }
    except AnsibleError as error:
        raise AccessRefusedError(
            "a vars file cannot be read without its secret, so the effective access "
            f"settings are unknown: {error.message}"
        ) from error


def read_state(
    host_vars_dir: Path,
    readable: list[Path],
    hosts: list[str],
    loaded: tuple[InventoryManager, VariableManager],
) -> AccessState:
    """
    Args:
        host_vars_dir: the directory holding one ``<host>.yml`` per host.
        readable: the host_vars directory of every ``--inventory``.
        hosts: the edge hosts, in inventory order.
        loaded: the result of ``load_inventory``.

    Raises:
        AccessRefusedError: when a level the CLI does not write decides an access
            key, an owned key is not effective, Ansible reads any other host_vars
            entry of an edge host than its ``<host>.yml``, a source or class name
            reads as a boolean, the edge hosts declare different access settings,
            a host_vars file is a symlink, or an access key is no literal mapping.
    """
    try:
        return checked_state(host_vars_dir, readable, hosts, loaded)
    except AccessRefusedError:
        raise
    except (ValueError, TypeError, ReferenceError, AttributeError) as error:
        raise AccessRefusedError(
            f"the access settings of {', '.join(hosts)} are no literal YAML "
            f"mappings the CLI can rewrite ({type(error).__name__}: {error})"
        ) from error


def checked_state(
    host_vars_dir: Path,
    readable: list[Path],
    hosts: list[str],
    loaded: tuple[InventoryManager, VariableManager],
) -> AccessState:
    """
    Args:
        host_vars_dir: the directory holding one ``<host>.yml`` per host.
        readable: the host_vars directory of every ``--inventory``.
        hosts: the edge hosts, in inventory order.
        loaded: the result of ``load_inventory``.

    Returns:
        The access state of ``read_state`` once every level agrees.

    Raises:
        AccessRefusedError: as ``read_state``.
    """
    refuse_symlinks(host_vars_dir, hosts)
    refuse_foreign_files(host_vars_dir, readable, hosts)
    documents = {host: load_document(host_vars_dir / f"{host}.yml") for host in hosts}
    owned = {host: access_settings(document) for host, document in documents.items()}
    resolved = effective_vars(loaded, hosts)
    refuse_untyped_names(hosts, resolved)
    refuse_foreign_levels(host_vars_dir, hosts, owned, resolved)
    refuse_divergence(hosts, owned)
    inherited = tuple(
        host
        for host in hosts
        if APPLICATIONS_KEY not in documents[host]
        and resolved[host].get(APPLICATIONS_KEY)
    )
    return dataclasses.replace(
        host_state(next(iter(documents.values()), {})),
        inherited_applications=inherited,
    )


def untyped_scalar(value: Any) -> str | None:
    """
    Args:
        value: a source or class name, or a class member, as Ansible read it.

    Returns:
        What the unquoted YAML word became, or None for any other value.
    """
    if isinstance(value, bool):
        return (
            "an unquoted YAML 1.1 bool word (yes, no, on, off, true, false), "
            "which Ansible reads as a boolean"
        )
    if value is None:
        return "a YAML null (null or ~), which Ansible reads as None"
    return None


def refuse_untyped_names(
    hosts: list[str], resolved: Mapping[str, Mapping[str, Any]]
) -> None:
    """
    Args:
        hosts: the edge hosts.
        resolved: each host mapped to its variables as Ansible resolves them.

    Raises:
        AccessRefusedError: when Ansible reads a source or class name, or a class
            member, as a boolean or null instead of a string.
    """
    for host in hosts:
        found = untyped_names(resolved[host])
        if found:
            raise AccessRefusedError(
                f"{host}: {'; '.join(found)}; no source or class may take such a "
                "name, so rename it"
            )


def untyped_names(variables: Mapping[str, Any]) -> list[str]:
    """
    Args:
        variables: one host's variables as Ansible resolves them.

    Returns:
        Every source or class name, or class member, Ansible reads as a boolean
        or null, with where it sits.
    """
    return [
        f"{where} holds {untyped_scalar(value)}"
        for where, value in named_entries(variables)
        if untyped_scalar(value)
    ]


def named_entries(variables: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """
    Args:
        variables: one host's variables as Ansible resolves them.

    Returns:
        Every source name, class name and class member, each with where it sits.
    """
    sources, classes = (variables.get(key) for key in (SOURCES_KEY, CLASSES_KEY))
    sources = sources if isinstance(sources, Mapping) else {}
    classes = classes if isinstance(classes, Mapping) else {}
    members = [
        (f"{CLASSES_KEY}.{name}", member)
        for name, listed in classes.items()
        if isinstance(listed, list)
        for member in listed
    ]
    return [
        *((f"{SOURCES_KEY}.{name}", name) for name in sources),
        *((f"{CLASSES_KEY}.{name}", name) for name in classes),
        *members,
    ]


def refuse_foreign_levels(
    host_vars_dir: Path,
    hosts: list[str],
    owned: Mapping[str, Mapping[str, Any]],
    resolved: Mapping[str, Mapping[str, Any]],
) -> None:
    """
    Args:
        host_vars_dir: the directory holding one ``<host>.yml`` per host.
        hosts: the edge hosts, in inventory order.
        owned: each host mapped to the access settings its host_vars file holds.
        resolved: each host mapped to its variables as Ansible resolves them.

    Raises:
        AccessRefusedError: when another inventory level decides an access key,
            or a key the host_vars file holds is missing from the effective
            variables.
    """
    effective = {host: access_settings(resolved[host]) for host in hosts}
    for host in hosts:
        for key in sorted(set(effective[host]) | set(owned[host])):
            if key not in effective[host]:
                raise AccessRefusedError(
                    f"{host}: {key} of {host_vars_dir / (host + '.yml')} is not in "
                    "the variables Ansible resolves for the host, so Ansible does "
                    "not read that file"
                )
            if effective[host][key] != owned[host].get(key):
                raise AccessRefusedError(
                    f"{host}: {key} is decided by an inventory level other than "
                    f"{host_vars_dir / (host + '.yml')}; move it there, the only "
                    "level infinito access writes"
                )


def refuse_divergence(hosts: list[str], owned: Mapping[str, Any]) -> None:
    """
    Args:
        hosts: the edge hosts.
        owned: each host mapped to the access settings its host_vars file holds.

    Raises:
        AccessRefusedError: when the edge hosts declare different access settings.
    """
    first = next(iter(owned.values()), {})
    if any(settings != first for settings in owned.values()):
        raise AccessRefusedError(
            f"the edge hosts {', '.join(hosts)} declare different access "
            "settings; align their host_vars first"
        )


def host_state(document: Any) -> AccessState:
    """
    Args:
        document: the parsed host_vars file.

    Returns:
        The access state the document declares, defaults filled in.

    Raises:
        AccessRefusedError: when an access key holds anything but a literal mapping.
    """
    refuse_non_literal(document)
    applications = document.get(APPLICATIONS_KEY) or {}
    sources = {
        str(name): [
            str(cidr) for cidr in ([value] if isinstance(value, str) else value)
        ]
        for name, value in (document.get(SOURCES_KEY) or {}).items()
    }
    classes = {
        str(name): [str(member) for member in members]
        for name, members in (document.get(CLASSES_KEY) or default_classes()).items()
    }
    return AccessState(
        sources=sources,
        classes=classes,
        routes=route_overrides(applications),
        ports=port_overrides(applications),
    )


def refuse_non_literal(document: Any) -> None:
    """
    Args:
        document: the parsed host_vars file.

    Raises:
        AccessRefusedError: when an access key holds anything but a literal mapping.
    """
    for key in (SOURCES_KEY, CLASSES_KEY):
        if document.get(key) and not isinstance(document[key], Mapping):
            raise AccessRefusedError(f"{key} is not a literal mapping")
    for role, config in (document.get(APPLICATIONS_KEY) or {}).items():
        routes = (config or {}).get(ROUTES_KEY) if isinstance(config, Mapping) else None
        if routes and not isinstance(routes, Mapping):
            raise AccessRefusedError(
                f"applications.{role}.{ROUTES_KEY} is not a literal mapping"
            )


def route_overrides(applications: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """
    Args:
        applications: the ``applications`` mapping of a host_vars file.

    Returns:
        Each role mapped to route name mapped to its class override.
    """
    routes: dict[str, dict[str, str]] = {}
    for role, config in applications.items():
        declared = (config or {}).get(ROUTES_KEY) or {}
        for name, route in (declared.get(PATHS) or {}).items():
            if isinstance(route, dict) and CLASS in route:
                routes.setdefault(str(role), {})[str(name)] = str(route[CLASS])
    return routes


ServicePorts = dict[str, dict[str, str]]


def port_overrides(applications: Mapping[str, Any]) -> dict[str, ServicePorts]:
    """
    Args:
        applications: the ``applications`` mapping of a host_vars file.

    Returns:
        Each role mapped to service mapped to port key mapped to its class override.
    """
    ports: dict[str, ServicePorts] = {}
    for role, config in applications.items():
        declared = (config or {}).get(ROUTES_KEY) or {}
        for service, keys in (declared.get(PORTS) or {}).items():
            for port_key, klass in (keys or {}).items():
                ports.setdefault(str(role), {}).setdefault(str(service), {})[
                    str(port_key)
                ] = str(klass)
    return ports
