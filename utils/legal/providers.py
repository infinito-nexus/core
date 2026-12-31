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
        Every message for which :func:`require_processors` or :func:`merged`
        stops a deploy, except for a provider the inventory does not declare.
    """
    declared = _declared(instance)
    processors = (instance.get("legal") or {}).get("processors", [])
    problems = processors_problems(PROCESSORS, processors, vocabulary)
    for app in _choosing(roles):
        if app in declared:
            where = f"service_provider.{PROVIDERS}.{app}"
            problems += recipients_problems(where, declared[app], vocabulary)
    return problems


def _choosing(roles: dict[str, dict[str, Any]]) -> list[str]:
    return sorted(
        app
        for app, declaration in roles.items()
        if any(
            entry["recipients"] == INSTANCE_DECLARED
            for entry in declaration["processing"]
        )
    )


def _declared(instance: dict[str, Any]) -> dict[str, Any]:
    providers = (instance.get("legal") or {}).get("providers")
    return providers if isinstance(providers, dict) else {}


def undeclared(roles: dict[str, dict[str, Any]], instance: dict[str, Any]) -> list[str]:
    """
    Args:
        roles: deployed role mapped to its ``legal`` declaration.
        instance: the merged ``service_provider`` mapping.

    Returns:
        ``service_provider.legal.providers.<role>`` for every deployed role
        whose declaration leaves its recipients to the instance while the
        inventory names none, sorted.
    """
    declared = _declared(instance)
    return [
        f"service_provider.{PROVIDERS}.{app}"
        for app in _choosing(roles)
        if app not in declared
    ]


def merged(
    roles: dict[str, dict[str, Any]],
    instance: dict[str, Any],
    vocabulary: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """
    Args:
        roles: deployed role mapped to its ``legal`` declaration.
        instance: the merged ``service_provider`` mapping.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        ``roles`` with every ``recipients: instance`` replaced by the
        recipients ``service_provider.legal.providers.<role>`` declares.

    Raises:
        KeyError: a role leaves its recipients to the instance and the
            inventory declares none, naming every missing key.
        ValueError: a declared recipient breaks the schema, naming its key.
    """
    missing = undeclared(roles, instance)
    if missing:
        raise KeyError(f"{', '.join(missing)} not set")
    declared = _declared(instance)
    resolved = dict(roles)
    for app in _choosing(roles):
        where = f"service_provider.{PROVIDERS}.{app}"
        problems = recipients_problems(where, declared[app], vocabulary)
        if problems:
            raise ValueError("; ".join(problems))
        resolved[app] = {
            **roles[app],
            "processing": [
                {**entry, "recipients": list(declared[app])}
                if entry["recipients"] == INSTANCE_DECLARED
                else entry
                for entry in roles[app]["processing"]
            ],
        }
    return resolved
