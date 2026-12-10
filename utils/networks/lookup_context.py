"""Shared Ansible-side assembly for the network lookup plugins.

Every one of them needs the same four things before it can call into
:mod:`utils.networks.render`: the resolved variables, the deployment mode, a
service registry built from the merged applications, and closures over the
``config`` and ``database`` lookups. Building that once means a change to how
the registry or the closures are obtained cannot reach one lookup and miss
another.

Args of :func:`build_context` are documented on the function.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader

from utils.networks.dual_stack import role_subnet6
from utils.roles.applications.services.registry import (
    build_service_registry_from_applications,
)
from utils.templating.vars import resolve_var as resolve_var

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class NetworkLookupContext:
    """What a network lookup needs to call the renderers."""

    vars: dict[str, Any]
    templar: Any
    deployment_mode: str
    registry: dict[str, dict[str, Any]]
    application_ids: tuple[str, ...]
    lookup_config: Callable[[str, str, Any], Any]
    lookup_database: Callable[[str, str], Any]


def build_context(
    lookup: Any,
    variables: dict[str, Any] | None,
    *,
    honour_mode_force: bool = True,
) -> NetworkLookupContext:
    """Assemble the shared context for a network lookup.

    Args:
        lookup: the LookupModule instance, for its templar and loader.
        variables: the variables Ansible passed to ``run``.
        honour_mode_force: let ``compose_mode_force`` override DEPLOYMENT_MODE.
    """
    templar = getattr(lookup, "_templar", None)
    vars_ = variables or getattr(templar, "available_variables", {}) or {}

    deployment_mode = str(resolve_var(templar, vars_.get("DEPLOYMENT_MODE", "compose")))
    if honour_mode_force:
        mode_force = resolve_var(templar, vars_.get("compose_mode_force", ""))
        deployment_mode = str(mode_force or deployment_mode).strip()

    applications = lookup_loader.get(
        "applications", loader=lookup._loader, templar=templar
    ).run([], variables=vars_)[0]

    config_lookup = lookup_loader.get("config", loader=lookup._loader, templar=templar)
    database_lookup = lookup_loader.get(
        "database", loader=lookup._loader, templar=templar
    )

    def _lookup_config(app: str, path: str, default: Any) -> Any:
        return config_lookup.run([app, path, default], variables=vars_)[0]

    def _lookup_database(app: str, key: str) -> Any:
        return database_lookup.run([app, key], variables=vars_)[0]

    return NetworkLookupContext(
        vars=vars_,
        templar=templar,
        deployment_mode=deployment_mode,
        registry=build_service_registry_from_applications(applications),
        application_ids=tuple(sorted(applications)),
        lookup_config=_lookup_config,
        lookup_database=_lookup_database,
    )


def required_var(ctx: NetworkLookupContext, name: str) -> Any:
    """A play var, rendered.

    Args:
        ctx: what :func:`build_context` returned.
        name: the variable name.

    Raises:
        AnsibleError: the variable is undefined.
    """
    value = resolve_var(ctx.templar, ctx.vars.get(name))
    if value is None:
        raise AnsibleError(f"{name} is required in variables")
    return value


def context_subnet6(
    ctx: NetworkLookupContext, application_id: str, deployment_mode: str
) -> str:
    """The IPv6 /64 of a role network under the play's families and ULA prefix.

    Args:
        ctx: what :func:`build_context` returned.
        application_id: the role whose network is asked for.
        deployment_mode: compose or swarm, as the caller renders it.

    Returns:
        What :func:`utils.networks.dual_stack.role_subnet6` returns.

    Raises:
        AnsibleError: ``NETWORK_IP_FAMILIES`` or ``NETWORK_ULA_PREFIX`` is
            undefined.
    """
    families = required_var(ctx, "NETWORK_IP_FAMILIES")
    ula_prefix = str(required_var(ctx, "NETWORK_ULA_PREFIX")).strip()
    return role_subnet6(
        application_id,
        ipv6_active="ipv6" in families,
        ula_prefix=ula_prefix,
        deployment_mode=deployment_mode,
        registry=ctx.registry,
        application_ids=ctx.application_ids,
        lookup_config=ctx.lookup_config,
        lookup_database=ctx.lookup_database,
    )
