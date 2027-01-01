from __future__ import annotations

from typing import Any

from utils.legal.schema import (
    INSTANCE_DECLARED,
    processors_problems,
    recipients_problems,
)

PROVIDERS = "legal.providers"
PROCESSORS = "service_provider.legal.processors"


def require_processors(instance: dict[str, Any], vocabulary: dict[str, Any]) -> None:
    """
    Args:
        instance: the merged ``service_provider`` mapping.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Raises:
        ValueError: an entry of ``service_provider.legal.processors`` breaks
            the schema, naming its key.
    """
    problems = processors_problems(
        PROCESSORS, instance["legal"]["processors"], vocabulary
    )
    if problems:
        raise ValueError("; ".join(problems))


def refused(
    roles: dict[str, dict[str, Any]],
    instance: dict[str, Any],
    vocabulary: dict[str, Any],
) -> list[str]:
    """
    Args:
        roles: deployed role mapped to its ``legal`` declaration.
        instance: the ``service_provider`` mapping of the inventory.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        Every message for which :func:`require_processors` or
        :func:`recipients_by_hand` stops a deploy.
    """
    processors = (instance.get("legal") or {}).get("processors", [])
    listed = by_hand(instance)
    problems = processors_problems(PROCESSORS, processors, vocabulary)
    for app in choosing(roles):
        if app in listed:
            problems += recipients_problems(provider_key(app), listed[app], vocabulary)
    return problems


def provider_key(app: str) -> str:
    """
    Args:
        app: a role that leaves its recipients to the instance.

    Returns:
        The inventory key that lists the recipients of the role by hand.
    """
    return f"service_provider.{PROVIDERS}.{app}"


def choosing(roles: dict[str, dict[str, Any]]) -> list[str]:
    """
    Args:
        roles: deployed role mapped to its ``legal`` declaration.

    Returns:
        The roles that leave recipients to the instance, sorted.
    """
    return sorted(
        app
        for app, declaration in roles.items()
        if any(
            entry["recipients"] == INSTANCE_DECLARED
            for entry in declaration["processing"]
        )
    )


def by_hand(instance: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        instance: the merged ``service_provider`` mapping.

    Returns:
        ``service_provider.legal.providers``, empty when the inventory sets none.
    """
    providers = (instance.get("legal") or {}).get("providers")
    return providers if isinstance(providers, dict) else {}


def named_by_hand(instance: dict[str, Any]) -> frozenset[str]:
    """
    Args:
        instance: the merged ``service_provider`` mapping.

    Returns:
        The roles whose list in ``service_provider.legal.providers`` is not
        empty. An empty list names nobody, so it is no answer while a provider
        is known without it.
    """
    return frozenset(app for app, listed in by_hand(instance).items() if listed != [])


def recipients_by_hand(
    app: str, instance: dict[str, Any], vocabulary: dict[str, Any]
) -> list[dict[str, Any]]:
    """
    Args:
        app: a role ``service_provider.legal.providers`` names.
        instance: the merged ``service_provider`` mapping.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        The recipients the inventory lists for the role.

    Raises:
        ValueError: a listed recipient breaks the schema, naming its key.
    """
    listed = by_hand(instance)[app]
    problems = recipients_problems(provider_key(app), listed, vocabulary)
    if problems:
        raise ValueError("; ".join(problems))
    return list(listed)


def with_recipients(
    declaration: dict[str, Any], recipients: list[dict[str, Any]]
) -> dict[str, Any]:
    """
    Args:
        declaration: a ``legal`` declaration that leaves recipients to the instance.
        recipients: the recipients that take the place of the marker.

    Returns:
        The declaration with every ``recipients: instance`` replaced. A role
        that uses AI runs its models at a provider when there is a recipient
        and on the instance when there is none; each replaced entry says the
        same under ``models``, also for a role that runs no model itself.
    """
    models = "provider" if recipients else "instance"
    facts = declaration["ai"]
    if facts["models"] != "none":
        facts = {**facts, "models": models}
    return {
        **declaration,
        "processing": [
            {**entry, "recipients": list(recipients), "models": models}
            if entry["recipients"] == INSTANCE_DECLARED
            else entry
            for entry in declaration["processing"]
        ],
        "ai": facts,
    }
