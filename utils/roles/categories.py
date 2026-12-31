"""Category-tree SPOT.

``meta/categories.yml`` at the repository root declares the nested
category tree every role name is derived from: the dash-joined path of a
node is the role's category prefix (``web`` -> ``app`` yields
``web-app-*``), and nodes carry the ``invokable``, ``stage``, ``modes``
and ``run_after`` policy the dispatcher, the stage lookup and the
inventory generator read.

This module owns the file's location and the tree-walking primitives.
Consumers MUST resolve the path through :func:`categories_file` rather
than spelling it themselves, so a future move touches one line.

:data:`FILE_META_CATEGORIES` stays repository-root *relative* and is not
pre-joined onto ``PROJECT_ROOT`` at import time on purpose: the root is
not fixed. ``utils.roles.validation.invokable`` is exercised against a
patched ``PROJECT_ROOT`` and test fixtures build the file inside a
temporary tree. A module level absolute constant would freeze the root at
import time and silently ignore both.

The file is not optional. It lives beside ``roles/``, which the packaging
config excludes from the wheel just as it excludes ``meta/``, so any
context that can resolve a role name also carries this file. A missing
file is a broken checkout and raises rather than degrading to an empty
category tree, which would silently strip every category prefix off every
role name.

Keep this module free of Ansible imports and cheap to import: it is
pulled in by ``plugins/filter/invokable_paths.py``, which runs in
contexts where Ansible is not installed (see
``tests/unit/python/utils/cache/test_data.py``).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

_LONGEST_FIRST: list[tuple[Mapping[str, Any] | None, tuple[str, ...]]] = [(None, ())]

FILE_META_CATEGORIES: str = "meta/categories.yml"
ROLE_NAME_PATTERN: re.Pattern[str] = re.compile(r"^[a-z0-9-]+(?:_[a-z0-9-]+)?$")


def role_name_error(name: str, root: Path | None = None) -> str | None:
    """
    Args:
        name: a role name, e.g. a registry key or an inventory group.
        root: tree whose category file is read; the repository root when
            omitted.

    Returns:
        ``None`` for a valid role name, else a message naming *name* and
        the fix when it breaks :data:`ROLE_NAME_PATTERN` or
        :func:`role_category` finds no category for it.
    """
    fix = (
        f"rename it to <category>-<entity> with a category of {FILE_META_CATEGORIES} "
        "(e.g. web-app-<entity>), using only a-z, 0-9, '-' and at most one '_', "
        "and rename its application_id alike"
    )
    if not ROLE_NAME_PATTERN.fullmatch(name):
        return f"{name}: '{name}' breaks the role naming convention; {fix}"
    if not role_category(name, root):
        return f"{name}: '{name}' starts with no role category; {fix}"
    return None


def categories_file(root: Path | None = None) -> Path:
    """Absolute path of the category file below *root*.

    Args:
        root: tree to resolve against; the repository root when omitted.
    """
    return (PROJECT_ROOT if root is None else root) / FILE_META_CATEGORIES


def load_categories_tree(categories_file):
    """Return the ``roles`` mapping of the category file.

    Args:
        categories_file: path-like of a ``meta/categories.yml``.
    """
    return load_yaml(categories_file)["roles"]


def flatten_categories(tree, prefix=""):
    """Flattens nested category tree to all possible category paths."""
    result = []
    for k, v in tree.items():
        current = f"{prefix}-{k}" if prefix else k
        result.append(current)
        if isinstance(v, dict):
            for sk, sv in v.items():
                if isinstance(sv, dict):
                    result.extend(flatten_categories({sk: sv}, current))
    return result


def category_paths_longest_first(tree: Mapping[str, Any]) -> tuple[str, ...]:
    """
    Args:
        tree: the mapping :func:`load_categories_tree` returned, read-only.

    Returns:
        The lower-cased category paths, longest first, computed once per tree
        object: ``load_yaml`` hands out one object until the file changes.
    """
    held, paths = _LONGEST_FIRST[0]
    if held is not tree:
        paths = tuple(
            sorted(
                (path.lower() for path in flatten_categories(tree)),
                key=len,
                reverse=True,
            )
        )
        _LONGEST_FIRST[0] = (tree, paths)
    return paths


def role_category(role_name: str, root: Path | None = None) -> str:
    """
    Args:
        role_name: a role directory name.
        root: tree to resolve against; the repository root when omitted.

    Returns:
        The dash-joined category path that *role_name* extends by ``-`` and a
        non-empty rest; empty when none does, *role_name* is itself a
        category path, or it holds an empty dash-separated segment (a
        leading, trailing or double dash).
    """
    paths = flatten_categories(load_categories_tree(categories_file(root)))
    if role_name in paths or "" in role_name.split("-"):
        return ""
    matches = [
        path
        for path in paths
        if role_name.startswith(f"{path}-") and len(role_name) > len(path) + 1
    ]
    return max(matches, key=len, default="")
