from __future__ import annotations

from typing import Any

from utils.legal.vocabulary import consent_categories


def consent_storage(
    roles: dict[str, dict[str, Any]], vocabulary: dict[str, Any]
) -> list[str]:
    """
    Args:
        roles: deployed role mapped to its declaration,
            ``utils.legal.facts.declarations``.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        The sorted, distinct names and ``*`` patterns of every cookie whose
        category needs consent; the consent script deletes them on a withdrawal.
    """
    needs = consent_categories(vocabulary)
    return sorted(
        {
            entry["name"]
            for declaration in roles.values()
            for entry in declaration["storage"]
            if entry["kind"] == "cookie" and entry["category"] in needs
        }
    )
