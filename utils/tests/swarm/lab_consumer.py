"""Pick the application that tests a provider role in a lab."""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleFilterError

from utils import PROJECT_ROOT
from utils.roles.applications.in_group_deps import applications_if_group_and_all_deps
from utils.roles.applications.services.registry import TOPOLOGY_GATED_LOOKUPS
from utils.roles.lifecycle import tested_lifecycles
from utils.roles.meta_lookup import services_lifecycle
from utils.sizes import to_bytes

_ROLES_DIR = PROJECT_ROOT / "roles"
_UNSIZED_CONTAINER = "256m"


def without_optional_codeploys(applications: dict[str, Any]) -> dict[str, Any]:
    """Turn off every service flag that is only true when its provider is
    co-deployed, so the walk keeps just what a role cannot run without.

    A flag survives when it is the literal ``True`` or depends on the
    deploy-time instance count (an HA engine's coordination store).

    Args:
        applications: round application configs.

    Returns:
        a copy with the optional co-deploy flags set to ``False``.
    """
    result = dict(applications)
    for role, config in applications.items():
        services = config.get("services") if isinstance(config, dict) else None
        if not isinstance(services, dict):
            continue
        patched = {
            key: (
                entry
                if not isinstance(entry, dict)
                or entry.get("enabled") is True
                or (
                    isinstance(entry.get("enabled"), str)
                    and any(gate in entry["enabled"] for gate in TOPOLOGY_GATED_LOOKUPS)
                )
                else {**entry, "enabled": False}
            )
            for key, entry in services.items()
        }
        result[role] = {**config, "services": patched}
    return result


def _is_tested_consumer(role: str, services: dict[str, Any], keys: set[str]) -> bool:
    """
    Args:
        role: the role id.
        services: the role's service entries.
        keys: service keys of the provider.

    Returns:
        Whether CI deploys the role, it has a Playwright suite and it enables
        one of *keys* with a literal ``true``.
    """
    return (
        services_lifecycle(services) in tested_lifecycles()
        and (_ROLES_DIR / role / "templates" / "playwright.env.j2").is_file()
        and any(
            isinstance(entry, dict) and entry.get("enabled") is True
            for key, entry in services.items()
            if key in keys
        )
    )


def lightest_consumer(
    provider: str,
    applications: dict[str, Any],
    service_registry: dict[str, Any],
    *,
    blocked: set[str],
) -> str | None:
    """Pick the consumer of *provider* that pulls the fewest roles into a lab.

    A consumer is a role with a Playwright suite whose own config enables one
    of *provider*'s service keys with a literal ``true``; group-gated flags
    do not count, because they only describe an optional co-deploy. Roles
    whose lifecycle CI never deploys do not count either.

    Args:
        provider: role offering the service (e.g. ``svc-db-postgres``).
        applications: round application configs the dep walk sees.
        service_registry: service key -> provider entry.
        blocked: roles the dep walk must not enter.

    Returns:
        the consumer role id, or ``None`` when no role qualifies. Ties break
        on the role id so the choice is stable.
    """
    keys = {
        key
        for key, entry in service_registry.items()
        if isinstance(entry, dict) and entry.get("role") == provider
    }
    candidates = sorted(
        role
        for role, config in applications.items()
        if role != provider
        and role not in blocked
        and isinstance(config, dict)
        and _is_tested_consumer(role, config.get("services") or {}, keys)
    )
    best: tuple[int, int, str] | None = None
    for role in candidates:
        memory = _own_memory_bytes(role, applications[role], service_registry)
        size = len(
            applications_if_group_and_all_deps(
                applications,
                [role],
                project_root=str(PROJECT_ROOT),
                roles_dir=str(_ROLES_DIR),
                service_registry=service_registry,
                blocked=blocked,
            )
        )
        if best is None or (memory, size, role) < best:
            best = (memory, size, role)
    return best[2] if best else None


def _own_memory_bytes(
    role: str, config: dict[str, Any], service_registry: dict[str, Any]
) -> int:
    """Estimate the memory a role reserves for the containers it runs itself.

    Args:
        role: the role id.
        config: the role's application config.
        service_registry: service key -> provider entry; keys another role
            provides are that role's containers, not this one's.

    Returns:
        the summed ``mem_reservation`` (falling back to ``mem_limit``, then
        a flat per-container size) of the role's own service entries.
    """
    total = 0
    for key, entry in (config.get("services") or {}).items():
        if not isinstance(entry, dict):
            continue
        provider = (service_registry.get(key) or {}).get("role")
        if provider and provider != role:
            continue
        raw = (
            entry.get("mem_reservation") or entry.get("mem_limit") or _UNSIZED_CONTAINER
        )
        try:
            total += to_bytes(str(raw)) or 0
        except AnsibleFilterError:
            continue
    return total
