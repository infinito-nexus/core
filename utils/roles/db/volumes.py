"""Which host holds the data of a central database engine in database HA on Swarm."""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.db.instances import (
    FORM_HA,
    FORM_STANDALONE,
    coordination_store_needed,
    data_engines,
    engine_hosts,
    engine_model,
    engine_word,
    ha_engines,
    sanitize_host_id,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

MANAGER_GROUP = "svc-swarm-manager"
MODE_SWARM = "swarm"


def standalone_volume(application_id: str) -> str:
    """Return the volume the standalone form of one engine uses.

    Args:
        application_id: engine role, e.g. ``svc-db-postgres``.
    """
    return f"{engine_word(application_id)}_data"


def host_volume(application_id: str, host: str) -> str:
    """Return the volume of an HA instance that did not adopt the standalone one.

    Args:
        application_id: engine role, e.g. ``svc-db-postgres``.
        host: inventory host of the instance.
    """
    return f"{standalone_volume(application_id)}_{sanitize_host_id(host)}"


def data_volume_candidates(
    groups: Mapping[str, Sequence[str]] | None, deployment_mode: str
) -> list[dict]:
    """Return the volumes to look at before an engine renders.

    Args:
        groups: Ansible ``groups``.
        deployment_mode: ``DEPLOYMENT_MODE``; only ``swarm`` has HA forms.

    Returns:
        ``{"host", "volumes"}`` for every listed host of an engine and for the
        first manager, where a standalone engine runs, sorted by host.
    """
    groups = groups or {}
    if deployment_mode != MODE_SWARM:
        return []
    volumes: dict[str, set[str]] = {}
    engines = (
        ha_engines()
        if coordination_store_needed(groups, deployment_mode)
        else data_engines()
    )
    for engine in sorted(engines):
        listed = engine_hosts(engine, groups)
        if not listed:
            continue
        for host in {*listed, *list(groups.get(MANAGER_GROUP) or [])[:1]}:
            volumes.setdefault(host, set()).update(
                {standalone_volume(engine), host_volume(engine, host)}
            )
    return [
        {"host": host, "volumes": sorted(volumes[host])} for host in sorted(volumes)
    ]


def founder(model: Mapping) -> dict:
    """Return the one instance that may create a new database.

    Args:
        model: a return value of :func:`utils.roles.db.instances.engine_model`.

    Returns:
        The instance with data in the standalone volume, else the first that
        holds data, else the one that keeps the standalone volume, else the
        first.
    """
    instances = model["instances"]
    holders = [instance for instance in instances if instance.get("has_data")]
    adopted = [instance for instance in instances if instance["legacy"]]
    ranked = [i for i in adopted if i in holders] + holders + adopted + list(instances)
    return ranked[0]


def data_conflicts(
    application_id: str,
    groups: Mapping[str, Sequence[str]] | None,
    deployment_mode: str,
    held: Mapping[str, Sequence[str]],
    stack_host: str,
) -> list[str]:
    """Return why the volumes of one engine leave open which data counts.

    Args:
        application_id: engine role, e.g. ``svc-db-postgres``.
        groups: Ansible ``groups``.
        deployment_mode: ``DEPLOYMENT_MODE``.
        held: inventory host to its volumes that hold data, and to the name
            with ``@ha-config`` behind it when an HA instance left its
            configuration; a host that did not answer is missing.
        stack_host: ``STACK_HOST``, where a standalone engine runs.
    """
    groups = groups or {}
    hosts = engine_hosts(application_id, groups)
    if deployment_mode != MODE_SWARM or not hosts:
        return []
    own = standalone_volume(application_id)
    form = engine_model(application_id, groups, deployment_mode)["form"]
    asked = list(dict.fromkeys([*hosts, stack_host]))
    adopted = [host for host in asked if own in held.get(host, [])]
    per_host = [
        host
        for host in asked
        if host_volume(application_id, host) in held.get(host, [])
    ]
    conflicts = []
    if form == FORM_HA:
        listed = [host for host in adopted if host in hosts]
        if len(listed) > 1:
            conflicts.append(
                f"{own} holds data on more than one host: {', '.join(listed)}"
            )
        both = [host for host in listed if host in per_host]
        if both:
            conflicts.append(
                f"{own} and the volume of an HA instance both hold data on {', '.join(both)}"
            )
    if form == FORM_STANDALONE:
        if per_host:
            conflicts.append(
                f"the engine would start standalone beside the data of an HA instance on {', '.join(per_host)}"
            )
        elsewhere = [host for host in adopted if host != stack_host]
        if elsewhere and stack_host not in adopted:
            conflicts.append(
                f"the engine would start empty on {stack_host}, but {own} holds data on {', '.join(elsewhere)}"
            )
        if f"{own}@ha-config" in held.get(stack_host, []):
            conflicts.append(
                f"an HA instance ran on {own} on {stack_host}, and with the configuration it left the engine would start read-only or never finish a write; follow 'Back to standalone' in roles/{application_id}/README.md"
            )
    return conflicts


def render_conflicts(
    application_id: str,
    groups: Mapping[str, Sequence[str]] | None,
    deployment_mode: str,
    held: Mapping[str, Sequence[str]],
) -> list[str]:
    """Return why the HA form of one engine cannot be rendered now.

    Args:
        application_id: engine role, e.g. ``svc-db-postgres``.
        groups: Ansible ``groups``.
        deployment_mode: ``DEPLOYMENT_MODE``.
        held: see :func:`data_conflicts`.
    """
    silent = [
        host for host in engine_hosts(application_id, groups or {}) if host not in held
    ]
    if deployment_mode != MODE_SWARM or not silent:
        return []
    return [f"nobody knows what the volumes hold on {', '.join(silent)}"]


def migration_conflicts(
    application_id: str,
    groups: Mapping[str, Sequence[str]] | None,
    deployment_mode: str,
    held: Mapping[str, Sequence[str]],
    stack_host: str,
) -> list[str]:
    """Return why a running standalone engine cannot become an HA cluster.

    Args:
        application_id: engine role, e.g. ``svc-db-postgres``.
        groups: Ansible ``groups``.
        deployment_mode: ``DEPLOYMENT_MODE``.
        held: see :func:`data_conflicts`.
        stack_host: ``STACK_HOST``, where the standalone engine runs.
    """
    own = standalone_volume(application_id)
    if f"{own}@ha-config" in held.get(stack_host, []):
        word = engine_word(application_id)
        return [
            f"an HA instance already ran on {own} on {stack_host}, and with the configuration it left the standalone engine would start read-only or never finish a write; remove the service {word}_{word} with 'docker service rm', which keeps the volume, and the HA form goes on with it"
        ]
    model = engine_model(application_id, groups, deployment_mode, held=held)
    conflicts = []
    if stack_host not in [instance["host"] for instance in model["instances"]]:
        conflicts.append(
            f"the engine runs on {stack_host}, which is not in its inventory group; list it there"
        )
    if own not in held.get(stack_host, []):
        conflicts.append(f"{own} on {stack_host}, where the engine runs, holds no data")
    others = [
        instance["host"]
        for instance in model["instances"]
        if instance.get("has_data") and instance["host"] != stack_host
    ]
    if others:
        conflicts.append(
            f"an older copy of the data lies on {', '.join(others)} and could win over the running engine; remove the volume an earlier HA form left there"
        )
    return conflicts
