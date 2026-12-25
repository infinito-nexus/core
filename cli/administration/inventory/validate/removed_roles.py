from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from yaml import YAMLError

from utils.cache.yaml import load_yaml_tagged
from utils.inventory.applications import INVENTORY_SUFFIXES, application_maps
from utils.inventory.groups import inventory_groups
from utils.roles.removed import (
    REMOVED_ROLES,
    removed_role_entries,
    removed_role_message,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def _application_maps(path: Path) -> list[Mapping[str, Any]]:
    if path.suffix not in INVENTORY_SUFFIXES:
        return []
    return list(application_maps(load_yaml_tagged(path)))


def validate_removed_roles(paths: Iterable[Path], roles_dir: str) -> list[str]:
    """
    Args:
        paths: the files of an inventory, YAML or INI. One that cannot be read
            is skipped with a warning, as by the other checks.
        roles_dir: the ``roles/`` directory the inventory is checked against.

    Returns:
        One message per removed role that a file still names.
    """
    roles = Path(roles_dir)
    entries: dict[str, list[str]] = {role: [] for role in REMOVED_ROLES}
    for path in sorted(paths):
        try:
            groups, maps = inventory_groups(str(path)), _application_maps(path)
        except (OSError, ValueError, YAMLError) as exc:
            print(f"Warning: Could not parse {path}: {exc}", file=sys.stderr)
            continue
        for role, found in entries.items():
            named = removed_role_entries(role, groups, {}, roles)
            for applications in maps:
                named += removed_role_entries(role, (), applications, roles)
            found.extend(f"{path}: {entry}" for entry in dict.fromkeys(named))
    return [
        removed_role_message(role, found) for role, found in entries.items() if found
    ]
