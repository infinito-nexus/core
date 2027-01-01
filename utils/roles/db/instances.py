"""Instance model for central database engines in database HA on Swarm."""

from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING

from utils.modes import COMPOSE, KUBERNETES, SWARM, require_arm
from utils.roles.entity.name import entity_name
from utils.roles.ha_lookup import (
    get_role_ha,
    get_role_service_keys,
    iter_roles_with_ha,
)
from utils.roles.meta_lookup import get_role_mode_enabled

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

SWARM_NODE_GROUP = "svc-swarm-node"
FORM_STANDALONE = "standalone"
FORM_HA = "ha"
FORM_CLUSTER = "cluster"
PRIMARY_PROBE_PREFIX = "primary-probe-"
PRIMARY_PROBE_HTTP = "http"


class DbInstancesError(ValueError):
    pass


def is_valid_quorum_size(count: int) -> bool:
    """Return True for 0, 1 or an odd count of at least 3.

    Args:
        count: number of members in a Raft- or etcd-style quorum group.
    """
    return count <= 1 or (count >= 3 and count % 2 == 1)


def ha_engines() -> frozenset[str]:
    """Return every role whose ``meta/services.yml`` primary entity declares
    ``ha.capable: true``."""
    return frozenset(iter_roles_with_ha())


def data_engines() -> frozenset[str]:
    """Return the HA-capable engines that hold data, i.e. all but the
    coordination store."""
    return frozenset(r for r in ha_engines() if not ha_spec(r)["coordination_store"])


def coordinated_engines() -> frozenset[str]:
    """Return the data engines that declare the coordination store's
    service in their ``meta/services.yml``, i.e. the ones that use it."""
    store = entity_name(coordination_store())
    return frozenset(r for r in data_engines() if store in get_role_service_keys(r))


def coordination_store() -> str:
    """Return the one HA-capable role that declares ``ha.coordination_store``."""
    stores = sorted(r for r in ha_engines() if ha_spec(r)["coordination_store"])
    if len(stores) != 1:
        raise DbInstancesError(
            "db_instances: exactly one role must declare ha.coordination_store, "
            f"found {stores}"
        )
    return stores[0]


def ha_spec(application_id: str) -> dict:
    """Return the normalised ``ha`` block of one role.

    Args:
        application_id: any role; one without an ``ha`` block is not capable.

    Returns:
        ``{"capable", "coordination_store", "host_group", "probe",
        "primary_probe", "backup", "sidecar", "endpoint"}`` where ``probe`` is
        the installed binary name of ``primary_probe`` (None without one),
        ``primary_probe`` is a script path or ``"http"`` for the shared
        probe of the ``ha.endpoint`` check, and ``backup`` is ``"sql"``,
        ``"files"`` or None.
    """
    raw = get_role_ha(application_id)
    capable = raw.get("capable") is True
    source = raw.get("primary_probe") if capable else None
    return {
        "capable": capable,
        "coordination_store": capable and raw.get("coordination_store") is True,
        "host_group": raw.get("host_group") if capable else None,
        "probe": (
            f"{PRIMARY_PROBE_PREFIX}{entity_name(application_id)}" if source else None
        ),
        "primary_probe": source,
        "backup": raw.get("backup") if capable else None,
        "sidecar": raw.get("sidecar") if capable else None,
        "endpoint": raw.get("endpoint") if capable else None,
    }


def primary_probes() -> list[dict]:
    """Return the primary probe every HA engine installs.

    Returns:
        ``{"name", "src", "application_id", "entity", "check_port",
        "check_path"}`` per engine. ``name`` is the binary installed next to
        ``resolve-db-primary``. A script probe carries its repository path
        in ``src`` and None in the check fields; an ``http`` probe carries
        None in ``src`` and the ``ha.endpoint`` check port key and path,
        which the installed wrapper hands to the shared HTTP probe.
    """
    probes = []
    for app_id in sorted(ha_engines()):
        spec = ha_spec(app_id)
        if not spec["probe"]:
            continue
        http = spec["primary_probe"] == PRIMARY_PROBE_HTTP
        endpoint = spec["endpoint"] or {}
        probes.append(
            {
                "name": spec["probe"],
                "src": None if http else spec["primary_probe"],
                "application_id": app_id,
                "entity": entity_name(app_id),
                "check_port": endpoint.get("check_port") if http else None,
                "check_path": endpoint.get("check_path") if http else None,
            }
        )
    return probes


def engine_word(application_id: str) -> str:
    if application_id not in ha_engines():
        raise DbInstancesError(
            f"db_instances: '{application_id}' is not an HA-capable engine role "
            "(its meta/services.yml primary entity declares no ha.capable)"
        )
    return entity_name(application_id)


def sanitize_host_id(hostname: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", hostname.lower()).strip("-")


def instance_volume_name(name: str, instance: dict | None) -> str:
    """Return the docker volume name one instance uses for a role volume.

    Args:
        name: the volume name declared in ``meta/volumes.yml``.
        instance: an entry of ``build_instances()["instances"]``, or None.
    """
    if not instance or instance.get("legacy") or not instance.get("host_id"):
        return name
    return f"{name}_{instance['host_id']}"


def _standalone_volume_host(
    volume: str, hosts: Sequence[str], held: Mapping[str, Sequence[str]]
) -> str | None:
    """Return the host whose HA instance keeps the standalone volume.

    Args:
        volume: name of the standalone volume.
        hosts: inventory hosts of the engine group, in inventory order.
        held: inventory host to its volumes that hold data.
    """
    for host in hosts:
        if volume in held.get(host, []):
            return host
    if any(
        f"{volume}_{sanitize_host_id(host)}" in held.get(host, []) for host in hosts
    ):
        return None
    return hosts[0]


def build_instances(
    application_id: str,
    hosts: Sequence[str],
    *,
    deployment_mode: str,
    swarm_nodes: Iterable[str] = (),
    legacy_volume_host: str | None = None,
    held: Mapping[str, Sequence[str]] | None = None,
) -> dict:
    """Return the instance list of one engine.

    Args:
        application_id: engine role, e.g. ``svc-db-postgres``.
        hosts: inventory hosts of the engine group, in inventory order.
        deployment_mode: ``DEPLOYMENT_MODE``; only ``swarm`` can render HA.
        swarm_nodes: hosts in ``svc-swarm-node``; every HA host must be one.
        legacy_volume_host: host already holding ``<engine>_data``; it keeps
            that volume instead of ``<engine>_data_<host-id>``. Defaults to
            the host ``held`` names for it, else to the first host while no
            host is known to hold data, else to none.
        held: inventory host to its volumes that hold data; a host that did
            not answer is missing, ``None`` when nobody asked.

    Returns:
        ``{"form": "standalone"|"ha"|"cluster", "instances": [...],
        "warnings": [...], "ha": ha_spec(application_id)}`` where each instance
        has ``host``, ``host_id``, ``service``, ``volume``, ``legacy``, and
        ``has_data`` when ``held`` knows its host. The form is ``cluster`` on
        kubernetes, where the cluster places the instances and the list is
        empty.

    Raises:
        ValueError: the engine has no form for the mode. On kubernetes that is
            every engine whose meta does not switch the mode on.
    """
    placed = get_role_mode_enabled(application_id, mode=KUBERNETES)
    arms = (COMPOSE, SWARM, *([KUBERNETES] if placed else []))
    require_arm(deployment_mode, arms, "db_instances")
    engine = entity_name(application_id)
    legacy_volume = f"{engine}_data"
    hosts = list(hosts)
    spec = ha_spec(application_id)

    if deployment_mode == KUBERNETES:
        return {"form": FORM_CLUSTER, "instances": [], "warnings": [], "ha": spec}

    if deployment_mode != "swarm" or len(hosts) <= 1 or not spec["capable"]:
        return {
            "form": FORM_STANDALONE,
            "instances": [
                {
                    "host": hosts[0] if hosts else None,
                    "host_id": None,
                    "service": engine,
                    "volume": legacy_volume,
                    "legacy": True,
                }
            ],
            "warnings": [],
            "ha": spec,
        }

    held = held or {}
    if legacy_volume_host is None:
        legacy_volume_host = _standalone_volume_host(legacy_volume, hosts, held)
    eligible = set(swarm_nodes)
    outside = [h for h in hosts if h not in eligible]
    if outside:
        raise DbInstancesError(
            f"db_instances: {application_id} lists hosts not in svc-swarm-node: "
            + ", ".join(outside)
        )

    seen: dict[str, str] = {}
    instances = []
    for host in hosts:
        host_id = sanitize_host_id(host)
        if host_id in seen:
            raise DbInstancesError(
                f"db_instances: hosts '{seen[host_id]}' and '{host}' collide "
                f"on host-id '{host_id}' in {application_id}"
            )
        seen[host_id] = host
        instance = {
            "host": host,
            "host_id": host_id,
            "service": f"{engine}-{host_id}",
            "legacy": host == legacy_volume_host,
        }
        instance["volume"] = instance_volume_name(legacy_volume, instance)
        if host in held:
            instance["has_data"] = instance["volume"] in held[host]
        instances.append(instance)

    warnings = []
    if len(hosts) == 2:
        warnings.append(
            f"{application_id} has 2 instances: there is no drain safety, "
            "losing either host stops writes. List 3 hosts for HA."
        )
    return {"form": FORM_HA, "instances": instances, "warnings": warnings, "ha": spec}


def host_hash(host_id: str, maximum: int) -> int:
    """Map a host-id to a stable integer in 1..maximum.

    Args:
        host_id: sanitized host id of an instance.
        maximum: largest value the engine accepts.
    """
    if not host_id:
        raise DbInstancesError("db_instances: host_id must be non-empty")
    return int(hashlib.sha256(host_id.encode()).hexdigest(), 16) % maximum + 1


def host_hash_map(
    host_ids: Iterable[str], derive: Callable[[str], int]
) -> dict[str, int]:
    """Return ``{host_id: derive(host_id)}`` for every host of an engine group.

    Args:
        host_ids: host-ids of every instance in the group.
        derive: per-host value, e.g. a server id built on :func:`host_hash`.

    Raises:
        DbInstancesError: a host is listed twice or two hosts share a value.
    """
    owners: dict[int, str] = {}
    result: dict[str, int] = {}
    for host_id in host_ids:
        if host_id in result:
            raise DbInstancesError(f"db_instances: host-id '{host_id}' listed twice")
        value = derive(host_id)
        if value in owners:
            raise DbInstancesError(
                f"db_instances: hosts '{owners[value]}' and '{host_id}' collide on "
                f"id {value}; rename one host"
            )
        owners[value] = host_id
        result[host_id] = value
    return result


def instance_service(
    application_id: str, instance: Mapping, service_key: str | None = None
) -> str:
    """Return the stack service key of one instance or of its per-host sidecar.

    Args:
        application_id: engine role, e.g. ``svc-db-redis``.
        instance: an entry of ``build_instances()["instances"]``.
        service_key: a sidecar service key such as ``sentinel``; ``None`` or
            the engine word names the instance itself.
    """
    engine = entity_name(application_id)
    if not service_key or service_key == engine:
        return instance["service"]
    if not instance.get("host_id"):
        raise DbInstancesError(
            f"db_instances: {application_id} sidecar '{service_key}' needs an "
            "HA instance with a host-id"
        )
    return f"{engine}-{service_key}-{instance['host_id']}"


def engine_hosts(application_id: str, groups: Mapping[str, Sequence[str]]) -> list[str]:
    """Return the inventory hosts of one engine.

    Args:
        application_id: engine role, e.g. ``svc-dcs-etcd``.
        groups: Ansible ``groups``; an empty engine group falls back to the
            group the role declares as ``ha.host_group``, if any.
    """
    hosts = list(groups.get(application_id) or [])
    fallback = ha_spec(application_id)["host_group"]
    if hosts or not fallback:
        return hosts
    return list(groups.get(fallback) or [])


def engine_model(
    application_id: str,
    groups: Mapping[str, Sequence[str]] | None,
    deployment_mode: str,
    *,
    legacy_volume_host: str | None = None,
    held: Mapping[str, Sequence[str]] | None = None,
) -> dict:
    """Return :func:`build_instances` of one engine for the inventory groups.

    Args:
        application_id: engine role, e.g. ``svc-db-postgres``.
        groups: Ansible ``groups``.
        deployment_mode: ``DEPLOYMENT_MODE``.
        legacy_volume_host: see :func:`build_instances`.
        held: see :func:`build_instances`.
    """
    groups = groups or {}
    return build_instances(
        application_id,
        engine_hosts(application_id, groups),
        deployment_mode=deployment_mode,
        swarm_nodes=list(groups.get(SWARM_NODE_GROUP) or []),
        legacy_volume_host=legacy_volume_host,
        held=held,
    )


def _truthy(value) -> bool:
    return value is True or str(value).strip().lower() in {"true", "yes", "on", "1"}


def ha_exposure_conflicts(
    application_id: str, app_config: Mapping, *, tor_reachable: bool
) -> list[str]:
    """Return why an engine cannot render its HA form with its current exposure.

    Args:
        application_id: engine role, e.g. ``svc-db-openldap``.
        app_config: the role's merged ``applications`` entry.
        tor_reachable: ``lookup('tor_reachable', application_id)``.

    Returns:
        One message per exposure that proxies to the published local port,
        which the HA form does not publish; empty when the form is safe.
    """
    conflicts = []
    services = (app_config or {}).get("services") or {}
    for key in sorted(services):
        network = (services[key] or {}).get("network") or {}
        if _truthy(network.get("public")):
            conflicts.append(
                f"{application_id}: services.{key}.network.public proxies to the "
                "local port, which the HA form does not publish"
            )
    if tor_reachable:
        conflicts.append(
            f"{application_id}: Tor reachability forwards to the local port, "
            "which the HA form does not publish"
        )
    return conflicts


def departed_instance_services(
    application_id: str,
    stack: str,
    live_services: Iterable[str],
    declared_services: Iterable[str],
) -> list[str]:
    """Return the live per-host services whose host left the engine group.

    Args:
        application_id: engine role, e.g. ``svc-db-redis``.
        stack: swarm stack name of the engine.
        live_services: ``docker stack services`` names, ``<stack>_<service>``.
        declared_services: service keys of the freshly rendered compose file.

    Returns:
        Sorted full service names to remove: live ``<engine>-*`` services
        (instances and their per-host sidecars) the compose file no longer
        declares. The bare ``<engine>`` service is never returned, and a role
        that is not HA-capable has no per-host instances, so none depart.
    """
    if application_id not in ha_engines():
        return []
    declared = set(declared_services)
    if not declared:
        raise DbInstancesError(
            f"db_instances: no declared services for {application_id}; "
            "refusing to compute departed instances from an empty compose file"
        )
    stack_prefix = f"{stack}_"
    instance_prefix = f"{engine_word(application_id)}-"
    departed = []
    for full_name in live_services:
        if not full_name.startswith(stack_prefix):
            continue
        name = full_name[len(stack_prefix) :]
        if name.startswith(instance_prefix) and name not in declared:
            departed.append(full_name)
    return sorted(departed)


def coordination_store_needed(
    groups: Mapping[str, Sequence[str]], deployment_mode: str
) -> bool:
    """Return True when at least one engine that uses the coordination
    store renders its HA form.

    Args:
        groups: Ansible ``groups``.
        deployment_mode: ``DEPLOYMENT_MODE``.
    """
    return deployment_mode != KUBERNETES and any(
        engine_model(engine, groups, deployment_mode)["form"] == FORM_HA
        for engine in sorted(coordinated_engines())
    )
