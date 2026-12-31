from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, Any

from utils.legal.vocabulary import MEASURING_ROLE

if TYPE_CHECKING:
    from collections.abc import Iterable

ESSENTIAL = "essential"
PREFERENCES = "preferences"
STATISTICS = "statistics"
ASKED = (STATISTICS, PREFERENCES)
REMOVABLE_KINDS = ("cookie", "local_storage", "session_storage")


def _names(
    declarations: Iterable[dict[str, Any]], category: str
) -> dict[str, list[str]]:
    entries = [
        entry
        for declaration in declarations
        for entry in declaration["storage"]
        if entry["category"] == category
    ]
    return {
        kind: sorted({entry["name"] for entry in entries if entry["kind"] == kind})
        for kind in REMOVABLE_KINDS
    }


def statistics_storage(roles: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """
    Args:
        roles: deployed role mapped to its declaration,
            ``utils.legal.facts.declarations``.

    Returns:
        Each kind of :data:`REMOVABLE_KINDS` mapped to the sorted, distinct
        names and ``*`` patterns of its entries in the category
        ``statistics``; the consent script deletes them once the visitor
        declines.
    """
    return _names(roles.values(), STATISTICS)


@cache
def share_a_name(one: str, other: str) -> bool:
    """
    Args:
        one: a declared name, ``*`` stands for any characters.
        other: another one.

    Returns:
        Whether some key matches both.
    """
    if not one or not other:
        return not (one + other).strip("*")
    if one[0] == "*":
        return share_a_name(one[1:], other) or share_a_name(one, other[1:])
    if other[0] == "*":
        return share_a_name(other, one)
    return one[0] == other[0] and share_a_name(one[1:], other[1:])


def _open_to_choice(
    category: str, roles: dict[str, dict[str, Any]], statistics: dict[str, str]
) -> bool:
    if category == STATISTICS and statistics["before"] == statistics["after"]:
        roles = {role: roles[role] for role in roles if role != MEASURING_ROLE}
    return any(_names(roles.values(), category).values())


def consent_question(
    roles: dict[str, dict[str, Any]], at_site: list[str], statistics: dict[str, str]
) -> dict[str, Any]:
    """
    Args:
        roles: deployed role mapped to its declaration,
            ``utils.legal.facts.declarations``.
        at_site: the roles whose entries the site can hold,
            ``utils.legal.facts.roles_at_site``.
        statistics: the levels Matomo measures at ``before`` and ``after``
            consent, both ``none`` without Matomo.

    Returns:
        ``ask``, the categories of :data:`ASKED` some deployed role declares,
        where the entries of Matomo count only while consent changes its
        level; ``remove``, the names of the category ``preferences`` at the site,
        which the consent script deletes until the visitor allows them; and
        ``keep``, the names of the category ``essential`` at the site that
        share a key with one of them, which it never touches. ``remove`` and
        ``keep`` map each kind of :data:`REMOVABLE_KINDS` to its names.
    """
    declared = [roles[role] for role in at_site]
    remove = _names(declared, PREFERENCES)
    essential = _names(declared, ESSENTIAL)
    return {
        "ask": [
            category
            for category in ASKED
            if _open_to_choice(category, roles, statistics)
        ],
        "remove": remove,
        "keep": {
            kind: [
                name
                for name in essential[kind]
                if any(share_a_name(name, other) for other in remove[kind])
            ]
            for kind in REMOVABLE_KINDS
        },
    }
