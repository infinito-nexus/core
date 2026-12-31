from __future__ import annotations

from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_MIGRATION

if TYPE_CHECKING:
    from collections.abc import Collection
    from pathlib import Path
    from typing import Any

BROKEN_KEY = "broken"

SCOPE_ALL = "all"

_ENTRY_KEYS = frozenset({"tag", "reason", "task"})

_CENTRAL_ENTRY_KEYS = _ENTRY_KEYS | {"scope"}


def _entries(document: Any) -> list[dict[str, Any]]:
    return document[BROKEN_KEY] if document else []


def broken_for(role: str, central: Any, own: Any) -> dict[str, str]:
    """Args:
        role: the role id.
        central: the parsed root ``meta/migration.yml``, empty when absent.
        own: the role's parsed ``meta/migration.yml``, empty when absent.

    Returns:
        the reason per release tag broken for *role*: every central entry
        whose ``scope`` is :data:`SCOPE_ALL` or lists *role*, plus every entry
        of *own*; reasons of one tag are joined.
    """
    reasons: dict[str, list[str]] = {}
    covering = [
        entry
        for entry in _entries(central)
        if entry["scope"] == SCOPE_ALL
        or (isinstance(entry["scope"], list) and role in entry["scope"])
    ]
    for entry in covering + _entries(own):
        reasons.setdefault(entry["tag"], []).append(entry["reason"])
    return {tag: "; ".join(found) for tag, found in reasons.items()}


def broken_baselines(role: str, root: Path = PROJECT_ROOT) -> dict[str, str]:
    """Returns:
    :func:`broken_for` over *root*'s ``meta/migration.yml`` and the one of
    *role*.
    """
    return broken_for(
        role,
        load_yaml_any(root / ROLE_FILE_META_MIGRATION, default_if_missing={}),
        load_yaml_any(
            root / "roles" / role / ROLE_FILE_META_MIGRATION, default_if_missing={}
        ),
    )


def _scope_problems(scope: Any, roles: Collection[str]) -> list[str]:
    if scope == SCOPE_ALL:
        return []
    if not isinstance(scope, list) or not scope:
        return [f"scope must be {SCOPE_ALL!r} or a non-empty list of role ids"]
    return [f"scope names unknown role {role!r}" for role in scope if role not in roles]


def _entry_problems(
    entry: Any,
    *,
    central: bool,
    known: Collection[str],
    eligible: Collection[str],
    roles: Collection[str],
) -> list[str]:
    if not isinstance(entry, dict):
        return ["is no mapping"]
    expected = _CENTRAL_ENTRY_KEYS if central else _ENTRY_KEYS
    keys = set(entry)
    problems = [f"misses {key!r}" for key in sorted(expected - keys)]
    problems += [f"carries unknown key {key!r}" for key in sorted(keys - expected)]
    problems += [
        f"{key} must be a non-empty string"
        for key in ("reason", "task")
        if key in entry and not (isinstance(entry[key], str) and entry[key].strip())
    ]
    if "tag" in entry and entry["tag"] not in known:
        problems.append(f"tag {entry['tag']!r} is no release tag")
    elif "tag" in entry and entry["tag"] not in eligible:
        problems.append(
            f"tag {entry['tag']} is stale: it left the baseline window, drop the entry"
        )
    if central and "scope" in entry:
        problems += _scope_problems(entry["scope"], roles)
    return problems


def marker_problems(
    document: Any,
    *,
    source: str,
    central: bool,
    known: Collection[str],
    eligible: Collection[str],
    roles: Collection[str],
) -> list[str]:
    """Args:
        document: a parsed ``meta/migration.yml``, empty when absent.
        source: its path, prefixed to every problem.
        central: whether it is the root file, whose entries carry ``scope``.
        known: every release tag of the repository.
        eligible: the release tags a baseline may be drawn from.
        roles: every role id.

    Returns:
        one line per problem; empty when *document* is valid.
    """
    if not document:
        return []
    if (
        not isinstance(document, dict)
        or set(document) != {BROKEN_KEY}
        or not isinstance(document[BROKEN_KEY], list)
    ):
        return [f"{source}: must hold exactly the key {BROKEN_KEY!r}, a list"]
    return [
        f"{source}: {BROKEN_KEY}[{index}] {problem}"
        for index, entry in enumerate(document[BROKEN_KEY])
        for problem in _entry_problems(
            entry, central=central, known=known, eligible=eligible, roles=roles
        )
    ]
