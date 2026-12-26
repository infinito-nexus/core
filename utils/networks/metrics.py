"""Who reads the native metrics of a role, derived from the role that serves them.

``services.prometheus.native_metrics`` in ``meta/services.yml`` names the port a
role opens for the provider of ``prometheus``. That provider joins the network of
the role, although the role is the one that consumes ``prometheus``: the
connection runs against the direction of the overlay consumers in
:mod:`utils.networks.attachments`. Keys of ``native_metrics``:

* ``enabled``: whether the role serves metrics
* ``port``: the one port the reader calls
* ``service_key``: the service behind it. Default: the entity name
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.modes import KUBERNETES, SWARM
from utils.networks import _coerce_bool
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

METRICS_KEY = "prometheus"
NATIVE_METRICS = "native_metrics"
SCRAPE_TEMPLATE = "templates/prometheus.yml.j2"


@dataclass(frozen=True)
class Reader:
    """The one port of a role that another role reads.

    Attributes:
        role: the role that reads.
        service: the service that answers.
        port: its port.
    """

    role: str
    service: str
    port: int


def _config(
    lookup_config: Callable[[str, str, Any], Any], role: str, key: str, default: Any
) -> Any:
    return lookup_config(
        role, f"services.{METRICS_KEY}.{NATIVE_METRICS}.{key}", default
    )


def compose_mode_force(role: str, roles_dir: Path) -> str:
    """
    Args:
        role: the role directory name.
        roles_dir: the directory that holds the roles.

    Returns:
        The literal ``compose_mode_force`` from the role's vars, or ``""`` when
        it is absent or a Jinja expression, which cannot be resolved from the
        variable scope of the reader.
    """
    data = load_yaml_any(
        str(roles_dir / role / ROLE_FILE_VARS_MAIN), default_if_missing={}
    )
    raw = data.get("compose_mode_force") if isinstance(data, dict) else None
    value = "" if raw is None else str(raw).strip()
    return "" if "{{" in value else value


def serves_metrics(
    role: str,
    deployment_mode: str,
    lookup_config: Callable[[str, str, Any], Any],
    roles_dir: Path,
) -> bool:
    """
    Args:
        role: the role that may serve metrics.
        deployment_mode: compose, swarm or kubernetes.
        lookup_config: config value accessor.
        roles_dir: the directory that holds the roles.

    Returns:
        Whether the reader scrapes it: the role serves metrics, ships the
        scrape job, and lies on a network the reader can join. Under swarm that
        leaves out a role on a node-local bridge and one pinned to compose, on
        kubernetes one that does not use :data:`METRICS_KEY`.
    """
    if not _coerce_bool(_config(lookup_config, role, "enabled", False)):
        return False
    if not (roles_dir / role / SCRAPE_TEMPLATE).is_file():
        return False
    if deployment_mode == KUBERNETES:
        return _coerce_bool(
            lookup_config(role, f"services.{METRICS_KEY}.enabled", False)
        )
    if deployment_mode != SWARM:
        return True
    return not (
        _coerce_bool(lookup_config(role, "networks.local.force_bridge", False))
        or compose_mode_force(role, roles_dir) == "compose"
    )


def metrics_endpoint(
    role: str, lookup_config: Callable[[str, str, Any], Any]
) -> tuple[str, int]:
    """
    Args:
        role: the role that serves metrics.
        lookup_config: config value accessor.

    Returns:
        The service that answers and its port.

    Raises:
        ValueError: the role names no port.
    """
    port = str(_config(lookup_config, role, "port", "") or "").strip()
    if not port.isdigit():
        raise ValueError(
            f"{role}: services.{METRICS_KEY}.{NATIVE_METRICS}.port is no port: {port!r}"
        )
    service = str(_config(lookup_config, role, "service_key", "") or "").strip()
    return service or entity_name(role), int(port)


def metrics_reader(registry: dict[str, dict[str, Any]]) -> str:
    """
    Args:
        registry: service registry built from the merged applications.

    Returns:
        The role that provides :data:`METRICS_KEY`, or ``""``.
    """
    return str((registry.get(METRICS_KEY) or {}).get("role") or "")


def scraped_roles(
    registry: dict[str, dict[str, Any]],
    application_id: str,
    deployment_mode: str,
    roles: Iterable[str],
    lookup_config: Callable[[str, str, Any], Any],
    roles_dir: Path,
) -> tuple[str, ...]:
    """
    Args:
        registry: service registry built from the merged applications.
        application_id: the role whose networks are asked for.
        deployment_mode: compose, swarm or kubernetes.
        roles: the roles the reader may scrape.
        lookup_config: config value accessor.
        roles_dir: the directory that holds the roles.

    Returns:
        The roles whose network ``application_id`` joins to read their metrics,
        sorted; none for every role but the reader.
    """
    if application_id != metrics_reader(registry):
        return ()
    return tuple(
        role
        for role in sorted(set(roles) - {application_id})
        if serves_metrics(role, deployment_mode, lookup_config, roles_dir)
    )


def reader_of(
    registry: dict[str, dict[str, Any]],
    application_id: str,
    deployment_mode: str,
    roles: Iterable[str],
    lookup_config: Callable[[str, str, Any], Any],
    roles_dir: Path,
) -> Reader | None:
    """
    Args:
        registry: service registry built from the merged applications.
        application_id: the role that may serve metrics.
        deployment_mode: compose, swarm or kubernetes.
        roles: the roles the reader may be among.
        lookup_config: config value accessor.
        roles_dir: the directory that holds the roles.

    Returns:
        Who reads the metrics of ``application_id`` and where, or None when
        ``roles`` hold no reader or the role serves none.

    Raises:
        ValueError: the role serves metrics and names no port.
    """
    reader = metrics_reader(registry)
    if reader in ("", application_id) or reader not in set(roles):
        return None
    if not serves_metrics(application_id, deployment_mode, lookup_config, roles_dir):
        return None
    return Reader(reader, *metrics_endpoint(application_id, lookup_config))
