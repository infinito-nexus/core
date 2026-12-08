"""The CLI test role and the one predicate deciding whether a play runs it."""

from __future__ import annotations

from collections.abc import Mapping

from utils.roles.entity.name import entity_name

E2E_CLI_ROLE = "test-e2e-cli"


def e2e_cli_runs(services_by_role: Mapping[str, object], runtime: object) -> bool:
    """Return whether a play under ``runtime`` runs the CLI test role.

    Args:
        services_by_role: every role's ``services`` mapping, keyed by role id.
        runtime: the play's ``RUNTIME``.

    Returns:
        ``runtime`` is listed under ``required_by.runtimes`` of the role's own
        services entry.
    """
    services = services_by_role.get(E2E_CLI_ROLE)
    entry = (
        services.get(entity_name(E2E_CLI_ROLE))
        if isinstance(services, Mapping)
        else None
    )
    required = entry.get("required_by") if isinstance(entry, Mapping) else None
    runtimes = required.get("runtimes") if isinstance(required, Mapping) else None
    return runtime in (runtimes or [])
