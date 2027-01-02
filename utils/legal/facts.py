from __future__ import annotations

import re
from functools import reduce
from operator import getitem
from typing import TYPE_CHECKING, Any

from utils.domains.primary_domain import get_domain
from utils.legal.vocabulary import LEGAL_ROLE
from utils.roles.applications.services.registry import (
    build_service_registry_from_applications,
)
from utils.roles.required_by_coverage import role_is_invokable
from utils.tls.common import iter_domains

if TYPE_CHECKING:
    from collections.abc import Collection

AI_PURPOSE = "ai"


def is_on(value: Any) -> bool:
    """
    Args:
        value: a rendered service flag, a boolean or its string form.

    Returns:
        Whether the flag is switched on.
    """
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def ai_services(facts: dict[str, Any]) -> list[Any]:
    """
    Args:
        facts: the ``ai`` mapping of a declaration.

    Returns:
        The keys of ``meta/services.yml`` its AI runs through, empty when it
        names none.
    """
    service = facts.get("service", [])
    return service if isinstance(service, list) else [service]


def _services_are_off(application: dict[str, Any]) -> bool:
    services = ai_services(application["legal"]["ai"])
    return bool(services) and not any(
        is_on(application["services"][service]["enabled"]) for service in services
    )


def direct_way(services: dict[str, Any], path: str) -> dict[str, Any]:
    """
    Args:
        services: the ``services`` of a role, merged or as ``meta/services.yml``.
        path: its ``ai.direct``, dotted.

    Returns:
        The mapping at the path, with ``enabled`` and ``url``.

    Raises:
        KeyError, TypeError: the path leads to nothing.
    """
    return reduce(getitem, path.split("."), services)


def direct_url(application: dict[str, Any]) -> str | None:
    """
    Args:
        application: one role of the merged ``applications`` tree.

    Returns:
        The address the role sends its AI requests to while every AI service
        of the role is off, none while one is on or the way itself is off.
    """
    declaration = application.get("legal")
    if not isinstance(declaration, dict) or "direct" not in declaration["ai"]:
        return None
    way = direct_way(application["services"], declaration["ai"]["direct"])
    return (
        str(way["url"])
        if is_on(way["enabled"]) and _services_are_off(application)
        else None
    )


def ai_is_off(application: dict[str, Any]) -> bool:
    """
    Args:
        application: one role of the merged ``applications`` tree.

    Returns:
        Whether its AI runs through services, every one of them is off and the
        role takes no direct way to a provider instead.
    """
    return (
        isinstance(application.get("legal"), dict)
        and _services_are_off(application)
        and direct_url(application) is None
    )


def days_of(services: dict[str, Any], path: str) -> int:
    """
    Args:
        services: the ``services`` of a role, merged or as ``meta/services.yml``.
        path: the ``days`` of a ``retention``, dotted.

    Returns:
        The number of days the setting at the path holds.

    Raises:
        ValueError: the path leads to no whole number of days from 1 on.
    """
    try:
        value = reduce(getitem, path.split("."), services)
    except (KeyError, TypeError):
        value = None
    if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]*", str(value)):
        raise ValueError(
            f"services.{path} must be a whole number of days from 1 on, not {value!r}"
        )
    return int(value)


def _counted(
    declaration: dict[str, Any], application: dict[str, Any]
) -> dict[str, Any]:
    return {
        **declaration,
        "processing": [
            {
                **entry,
                "retention": {
                    "days": days_of(application["services"], entry["retention"]["days"])
                },
            }
            if isinstance(entry.get("retention"), dict)
            else entry
            for entry in declaration["processing"]
        ],
    }


def in_use(application: dict[str, Any], listed: bool) -> dict[str, Any]:
    """
    Args:
        application: one role of the merged ``applications`` tree.
        listed: whether the inventory names a recipient of the role by hand,
            which says that it talks to a provider without a service.

    Returns:
        Its ``legal`` declaration, empty without one. While every service
        ``ai.service`` names is off, the way ``ai.direct`` names is off too and
        the role is not ``listed``, the application talks to no AI system, so
        the declaration comes back without its AI processing and with every
        ``ai`` fact off.
    """
    declaration = application.get("legal")
    if not isinstance(declaration, dict):
        return {}
    if listed or not ai_is_off(application):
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
    applications: dict[str, Any], deployed: list[str], listed: Collection[str]
) -> dict[str, dict[str, Any]]:
    """
    Args:
        applications: the merged ``applications`` tree.
        deployed: the roles of the host, ``group_names``.
        listed: the roles a recipient is named for by hand,
            ``utils.legal.providers.named_by_hand``.

    Returns:
        Every deployed role, listed or used as a shared service, mapped to
        its ``legal`` declaration.
    """
    return collect(applications, deployed, {}, listed)["roles"]


def collect(
    applications: dict[str, Any],
    deployed: list[str],
    domains: dict[str, Any],
    listed: Collection[str],
) -> dict[str, Any]:
    """
    Args:
        applications: the merged ``applications`` tree, ``lookup('applications')``.
        deployed: the roles of the host, ``group_names``.
        domains: application id mapped to its domains, ``lookup('domains')``.
        listed: the roles a recipient is named for by hand,
            ``utils.legal.providers.named_by_hand``.

    Returns:
        ``roles`` (deployed role mapped to its ``legal`` declaration, where a
        ``retention`` that names a setting holds the number of days in force),
        ``sites`` (role with a web face, one that declares ``native_entry``,
        mapped to its canonical domain), ``further`` (such a role mapped to
        every other domain it answers on), ``shared`` (role mapped to the
        deployed providers it uses), ``reached`` (role mapped to the
        declarations of such providers that read differently at its site,
        filled by ``utils.legal.gateway.reached``) and ``licences`` (role
        mapped to its ``license`` meta). A role counts as deployed when the host lists it
        or a listed role uses it as a shared service; a deployed role without
        a declaration is left out, :func:`without_declaration` names it.
    """
    shared = _shared(applications, deployed)
    roles = _declared(applications, _every(shared), listed)
    sites = _sites(list(shared), roles, domains)
    return {
        "roles": roles,
        "sites": sites,
        "further": {
            app: [domain for domain in iter_domains(domains[app]) if domain != site]
            for app, site in sites.items()
        },
        "shared": _declared_providers(shared, roles),
        "reached": {},
        "licences": _licences(applications, roles),
    }


def roles_at_site(facts: dict[str, Any], application_id: str) -> list[str]:
    """
    Args:
        facts: the mapping :func:`collect` returns for the host.
        application_id: the role a site belongs to.

    Returns:
        The declared roles whose entries a browser can hold at the site: the
        role itself, every shared service it uses and the legal role, whose
        script runs on every site.
    """
    shared = facts["shared"].get(application_id, [])
    candidates = dict.fromkeys([application_id, *shared, LEGAL_ROLE])
    return [role for role in candidates if role in facts["roles"]]


def without_declaration(applications: dict[str, Any], deployed: list[str]) -> list[str]:
    """
    Args:
        applications: the merged ``applications`` tree, ``lookup('applications')``.
        deployed: the roles of the host, ``group_names``.

    Returns:
        The deployed roles, listed or used as a shared service, that have to
        carry a ``legal`` declaration and do not, sorted; no legal page
        mentions them.
    """
    every = _every(_shared(applications, deployed))
    declared = _declared(applications, every, listed=())
    return [app for app in every if app not in declared and role_is_invokable(app)]


def _shared(applications: dict[str, Any], deployed: list[str]) -> dict[str, list[str]]:
    registry = build_service_registry_from_applications(applications)
    return {
        app: shared_providers(applications, app, registry)
        for app in deployed
        if app in applications
    }


def _every(shared: dict[str, list[str]]) -> list[str]:
    return sorted(set(shared).union(*shared.values()))


def _declared(
    applications: dict[str, Any], every: list[str], listed: Collection[str]
) -> dict[str, dict[str, Any]]:
    return {
        app: _counted(in_use(applications[app], app in listed), applications[app])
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
