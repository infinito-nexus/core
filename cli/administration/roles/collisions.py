"""Name collisions of external roles with in-tree and official roles."""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.custom import (
    CUSTOM_KEY,
    FORK_KEY,
    MANIFEST_FILE,
    SOURCE_KEY,
    is_custom,
    is_external,
)
from utils.roles.entity.name import get_entity_name

if TYPE_CHECKING:
    from collections.abc import Collection
    from pathlib import Path


def in_tree_roles(roles_dir: Path) -> list[str]:
    """Args:
        roles_dir: the core ``roles/``.

    Returns:
        The in-tree roles, sorted: every directory without the deprecated
        prefix and without a pull marker.
    """
    return [
        role.name
        for role in sorted(roles_dir.iterdir())
        if role.is_dir() and not is_custom(role.name) and not is_external(role)
    ]


def entity_collisions(declared: Collection[str], roles_dir: Path) -> list[str]:
    """Args:
        declared: the groups of the external roles.
        roles_dir: the core ``roles/`` holding the in-tree roles.

    Returns:
        One error per external role whose name or entity name an in-tree
        role holds; the in-tree role wins.
    """
    in_tree = {get_entity_name(name): name for name in in_tree_roles(roles_dir)}
    errors: list[str] = []
    for group in sorted(declared):
        entity = get_entity_name(group)
        if in_tree.get(entity) == group:
            errors.append(
                f"{group}: the in-tree role roles/{group} holds this name and wins; "
                "rename the external role and its application_id"
            )
        elif entity in in_tree:
            errors.append(
                f"{group}: entity name '{entity}' collides with the in-tree role {in_tree[entity]}"
            )
    return errors


def official_collisions(
    declared: Collection[str], listed: Collection[str]
) -> list[str]:
    """Args:
        declared: the groups an inventory marks with ``custom: true``, and
            the registry names it gives a ``source``.
        listed: the roles the registry lists.

    Returns:
        One error per such group whose name or entity name an official
        role holds; the registry wins. A deprecated-prefix group the
        registry lists keeps overriding its pin.
    """
    official = {get_entity_name(name): name for name in listed}
    errors: list[str] = []
    for group in sorted(declared):
        holder = official.get(get_entity_name(group))
        if holder is None or (holder == group and is_custom(group)):
            continue
        errors.append(
            f"{group}: {MANIFEST_FILE} lists the official role {holder}, which "
            f"wins over an inventory {CUSTOM_KEY} or {SOURCE_KEY}; to use the "
            f"pinned official role, declare the plain name {holder} (a host in "
            f"group {holder}, applications.{holder} without {CUSTOM_KEY} and "
            f"{SOURCE_KEY}); to run your own fork of it, name the fork under "
            f"applications.{holder}.{FORK_KEY} instead; to keep a private role, "
            "rename it and its application_id"
        )
    return errors
