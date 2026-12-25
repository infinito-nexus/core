from __future__ import annotations

from typing import Any

from utils.domains.primary_domain import get_domain
from utils.roles.applications.services.registry import (
    build_service_registry_from_applications,
)

AI_PURPOSE = "ai"


def is_on(value: Any) -> bool:
    """
    Args:
        value: a rendered service flag, a boolean or its string form.

    Returns:
        Whether the flag is switched on.
    """
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def in_use(application: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        application: one role of the merged ``applications`` tree.

    Returns:
        Its ``legal`` declaration, empty without one. While the service
        ``ai.service`` names is off, the application talks to no AI system,
        so the declaration comes back without its AI processing and with
        every ``ai`` fact off.
    """
    declaration = application.get("legal")
    if not isinstance(declaration, dict):
        return {}
    service = declaration.get("ai", {}).get("service")
    if service is None or is_on(application["services"][service]["enabled"]):
        return declaration
    return {
        **declaration,
        "processing": [
            entry
            for entry in declaration["processing"]
            if entry["purpose"] != AI_PURPOSE
        ],
        "ai": {"interaction": False, "synthetic": False, "models": "none"},
    }


def shared_providers(
    applications: dict[str, Any], application_id: str, registry: dict[str, Any]
) -> list[str]:
    """
    Args:
        applications: the merged ``applications`` tree.
        application_id: the consuming role.
        registry: service key mapped to its provider entry, as
            ``build_service_registry_from_applications`` returns it.

    Returns:
        The provider roles of every service the role has enabled and shared,
        sorted, without the role itself.
    """
    services = applications[application_id].get("services") or {}
    providers = {
        registry[key]["role"]
        for key, spec in services.items()
        if isinstance(spec, dict)
        and key in registry
        and is_on(spec.get("enabled"))
        and is_on(spec.get("shared"))
    }
    providers.discard(application_id)
    return sorted(providers)


def declarations(
    applications: dict[str, Any], deployed: list[str]
) -> dict[str, dict[str, Any]]:
    """
    Args:
        applications: the merged ``applications`` tree.
        deployed: the roles of the host, ``group_names``.

    Returns:
        Every deployed role, listed or used as a shared service, mapped to
        its ``legal`` declaration.
    """
    return collect(applications, deployed, {})["roles"]


def collect(
    applications: dict[str, Any], deployed: list[str], domains: dict[str, Any]
) -> dict[str, Any]:
    """
    Args:
        applications: the merged ``applications`` tree, ``lookup('applications')``.
        deployed: the roles of the host, ``group_names``.
        domains: application id mapped to its domains, ``lookup('domains')``.

    Returns:
        ``roles`` (deployed role mapped to its ``legal`` declaration),
        ``sites`` (role with a web face, one that declares ``native_entry``,
        mapped to its canonical domain), ``shared`` (role mapped to the
        deployed providers it uses) and ``licences`` (role mapped to its
        ``license`` meta). A role counts as deployed when the host lists it
        or a listed role uses it as a shared service; a deployed role without
        a declaration is left out, the lint ``test_legal_declared`` keeps that
        from happening in the repository.
    """
    registry = build_service_registry_from_applications(applications)
    listed = [app for app in deployed if app in applications]
    shared = {app: shared_providers(applications, app, registry) for app in listed}
    every = sorted(set(listed).union(*shared.values()))
    roles = _declared(applications, every)
    return {
        "roles": roles,
        "sites": _sites(listed, roles, domains),
        "shared": _declared_providers(shared, roles),
        "licences": _licences(applications, roles),
    }


def _declared(
    applications: dict[str, Any], every: list[str]
) -> dict[str, dict[str, Any]]:
    return {
        app: in_use(applications[app])
        for app in every
        if isinstance(applications.get(app, {}).get("legal"), dict)
    }


def _sites(
    listed: list[str], roles: dict[str, Any], domains: dict[str, Any]
) -> dict[str, str]:
    return {
        app: get_domain(domains, app)
        for app in listed
        if "native_entry" in roles.get(app, {}) and app in domains
    }


def _declared_providers(
    shared: dict[str, list[str]], roles: dict[str, Any]
) -> dict[str, list[str]]:
    return {
        app: [provider for provider in providers if provider in roles]
        for app, providers in shared.items()
        if app in roles
    }


def _licences(
    applications: dict[str, Any], roles: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    return {
        app: applications[app]["license"]
        for app in roles
        if isinstance(applications[app].get("license"), dict)
    }
