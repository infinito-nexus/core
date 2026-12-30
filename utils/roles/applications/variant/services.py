from __future__ import annotations

import functools
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from utils.cache.base import _deep_merge
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.registry import (
    build_service_registry_from_roles_dir,
)
from utils.roles.applications.topics import CONFIG_TOPICS, apply_topic, provider_of
from utils.roles.guide import GUIDE_SERVICE_KEY
from utils.roles.mapping import ROLE_FILE_META_SERVICES

SEMAPHORE_SERVICE_KEY = "semaphore"

PRIMARY_ONLY_SERVICE_KEYS: tuple[str, ...] = (GUIDE_SERVICE_KEY, SEMAPHORE_SERVICE_KEY)
"""Hosts every invokable role declares, each gated on the host's own group.

Walked as ordinary consumer edges, those gates would pull the guide host and
Semaphore into every round. A round keeps such an edge only on a primary app
whose resolved services switch it on as a literal ``true``; the host's own
rounds still deploy it, because a primary app is always part of its round."""

Claim = tuple[str, str, str, Any]
"""The role that claims, the service key, the topic and the demanded value."""

_MERGED_SERVICES: dict[
    tuple[str, int], tuple[tuple[int, int], Any, Any, list[Claim]]
] = {}


class NestedOverrideConflictError(RuntimeError):
    """Two roles in one round demand different config for one provider."""


def primary_only(services: Mapping[str, Any], *, primary: bool) -> dict[str, Any]:
    """``services`` with every primary-only host edge switched off, except
    where a primary app declares it as a literal ``true``.

    Args:
        services: a role's resolved services map.
        primary: whether the role is a primary app of the round.
    """
    result = dict(services)
    for key in PRIMARY_ONLY_SERVICE_KEYS:
        entry = result.get(key)
        if not isinstance(entry, Mapping):
            continue
        if primary and entry.get("enabled") is True:
            continue
        result[key] = {**entry, "enabled": False, "shared": False}
    return result


def _claims(role_name: str, services: Mapping[str, Any]) -> list[Claim]:
    """
    Args:
        role_name: the role that declares the services.
        services: its services map in one variant.

    Returns:
        What the role demands of its providers.
    """
    return [
        (role_name, service_key, topic, entry[topic])
        for service_key, entry in services.items()
        if isinstance(entry, Mapping)
        for topic in sorted(CONFIG_TOPICS & entry.keys())
    ]


def collect_provider_overrides(
    payloads: Mapping[str, Any], *, roles_dir: str
) -> dict[str, dict[str, Any]]:
    """Return ``{provider: {topic: value}}`` demanded by the round's payloads.

    Args:
        payloads: ``{role: variant payload}`` for one round.
        roles_dir: roles directory the service registry is built from.

    Raises:
        NestedOverrideConflictError: two roles demand different values for the
            same topic of the same provider.
    """
    claims: list[Claim] = []
    for role_name, payload in payloads.items():
        services = payload.get("services") if isinstance(payload, Mapping) else None
        if isinstance(services, Mapping):
            claims.extend(_claims(role_name, services))
    return _demanded(claims, roles_dir=roles_dir)


def _demanded(claims: list[Claim], *, roles_dir: str) -> dict[str, dict[str, Any]]:
    """
    Args:
        claims: what the roles of one round demand.
        roles_dir: roles directory the service registry is built from; a round
            without claims never pays for it.

    Returns:
        ``{provider: {topic: value}}``.

    Raises:
        NestedOverrideConflictError: two roles demand different values for the
            same topic of the same provider.
    """
    if not claims:
        return {}

    registry = build_service_registry_from_roles_dir(Path(roles_dir))
    demanded: dict[str, dict[str, Any]] = {}
    claimed_by: dict[tuple[str, str], str] = {}
    for role_name, service_key, topic, value in claims:
        provider = provider_of(service_key, registry)
        if not provider or provider == role_name:
            continue
        previous = claimed_by.get((provider, topic))
        if previous and demanded[provider][topic] != value:
            raise NestedOverrideConflictError(
                f"{role_name} and {previous} demand different "
                f"{topic!r} for {provider!r} in the same round; a "
                f"round deploys it once, so the two cannot both hold"
            )
        demanded.setdefault(provider, {})[topic] = value
        claimed_by[(provider, topic)] = role_name
    return demanded


def _apply_nested_service_maps(
    overrides: dict[str, dict], claims: list[Claim], *, roles_dir: str
) -> None:
    """Replace a pulled-in provider's services map with what the round demands.

    Only the ``services`` topic reaches this path: the closure walks service
    edges, so the other config topics a variant may override are the inventory
    bake's business.

    Args:
        overrides: ``{role: services map}``, mutated in place.
        claims: what these services maps demand.
        roles_dir: roles directory the service registry is built from.
    """
    for provider, topics in _demanded(claims, roles_dir=roles_dir).items():
        if "services" not in topics:
            continue
        overrides[provider] = apply_topic(overrides.get(provider), topics["services"])


@functools.cache
def _services_path(roles_dir: str, role_name: str) -> Path:
    """
    Args:
        roles_dir: the roles tree.
        role_name: the role.

    Returns:
        Its ``meta/services.yml``; the same object each time, because a path
        spells itself out once and a sweep asks for every role in every round.
    """
    return Path(roles_dir) / role_name / ROLE_FILE_META_SERVICES


def _merged_services(
    role_name: str, services_path: Path, index: int, variant: Mapping
) -> tuple[Any, list[Claim]]:
    """Return ``variant`` deep-merged onto ``meta/services.yml``, once per variant.

    An entry is reused only while the file keeps its mtime and size and
    ``variant`` is the very object it was built from, which
    :func:`get_variants` hands out until the variants file changes. The
    result is shared by every round that runs the variant, so nothing
    downstream may mutate it.

    Args:
        role_name: the role.
        services_path: its ``meta/services.yml``.
        index: the variant ``variant`` belongs to.
        variant: the variant's ``services`` block.

    Returns:
        The merged map, or ``None`` when the role has no readable
        ``meta/services.yml`` mapping, and what the map demands of providers.
    """
    try:
        stat = services_path.stat()
    except OSError:
        return None, []
    key = (str(services_path), index)
    signature = (stat.st_mtime_ns, stat.st_size)
    hit = _MERGED_SERVICES.get(key)
    if hit is not None and hit[0] == signature and hit[1] is variant:
        return hit[2], hit[3]
    try:
        base_services = load_yaml_any(services_path) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return None, []
    if not isinstance(base_services, Mapping):
        return None, []
    merged = _deep_merge(dict(base_services), dict(variant))
    claims = _claims(role_name, merged)
    _MERGED_SERVICES[key] = (signature, variant, merged, claims)
    return merged, claims


def overrides_for_assignment(
    active_index: Mapping[str, int],
    *,
    roles_dir: str,
    primary_app_variants: Mapping[str, int],
    variants_per_app: Mapping[str, list],
) -> dict[str, dict]:
    """Merge each role's assigned variant onto its ``meta/services.yml``.

    Args:
        active_index: role -> the variant index the round runs it in.
        roles_dir: roles directory the services maps are read from.
        primary_app_variants: the round's primary apps; only they keep the
            primary-only hosts their variant declares.
        variants_per_app: parsed variants per role.

    Returns:
        ``{role: merged services map}`` for every role with variants and a
        ``meta/services.yml``.
    """
    overrides: dict[str, dict] = {}
    claims: list[Claim] = []
    for role_name, variant_list in variants_per_app.items():
        if not variant_list:
            continue
        index = active_index[role_name]
        variant_payload = variant_list[index]
        if not isinstance(variant_payload, Mapping):
            variant_payload = {}
        variant_services = variant_payload.get("services", {})
        if not isinstance(variant_services, Mapping):
            continue
        merged, demands = _merged_services(
            role_name, _services_path(roles_dir, role_name), index, variant_services
        )
        if isinstance(merged, dict):
            claims.extend(demands)
            overrides[role_name] = primary_only(
                merged, primary=role_name in primary_app_variants
            )
    _apply_nested_service_maps(overrides, claims, roles_dir=roles_dir)
    return overrides
