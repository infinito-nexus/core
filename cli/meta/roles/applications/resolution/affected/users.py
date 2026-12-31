"""Applications that run or read a role without ``application_id``.

The search finds too many users rather than too few: an include, a galaxy
dependency, a quoted role name, a ``roles/<role>`` path and a bare YAML value
each count, whatever condition guards them. ``run_after`` does not, because an
ordering hint never brings a role into a deploy.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from cli.meta.roles.applications.resolution.combined.role_introspection import (
    has_application_id,
)
from utils.cache import files
from utils.cache.yaml import load_yaml_any
from utils.roles.invocations import file_invocations, role_invocations, role_names
from utils.roles.mapping import ROLE_FILE_META_MAIN

PROSE = (".md", ".rst")
BARE_VALUE_DIRS = ("tasks", "handlers", "vars", "defaults")

_NAMED_RE = re.compile(r"roles/([a-z0-9-]+)(?=[/'\"])|['\"]([a-z0-9][a-z0-9-]*)['\"]")
_BARE_VALUE_RE = re.compile(
    r"[:\-][ \t]+([a-z0-9][a-z0-9-]*)[ \t]*(?:#.*)?$", re.MULTILINE
)


def _named(text: str, *, bare: bool) -> set[str]:
    named = {path or quoted for path, quoted in _NAMED_RE.findall(text)}
    if bare:
        named.update(_BARE_VALUE_RE.findall(text))
    return named


def _dependencies(roles_path: Path, role: str) -> set[str]:
    meta = load_yaml_any(
        str(roles_path / role / ROLE_FILE_META_MAIN), default_if_missing=None
    )
    entries = meta.get("dependencies") if isinstance(meta, dict) else None
    return {
        str(entry.get("role") or entry.get("name"))
        if isinstance(entry, dict)
        else str(entry)
        for entry in entries or ()
    }


def _mentions(
    roles_path: Path, known: frozenset[str]
) -> tuple[dict[str, set[str]], set[str]]:
    """
    Args:
        roles_path: the roles tree.
        known: every existing role name.

    Returns:
        The names each role's files mention, and the names any file outside
        the roles tree mentions. Tests, prose and ``docs/`` do not count.
    """
    by_role: dict[str, set[str]] = {name: set() for name in known}
    shared: set[str] = set()
    for path, text in files.iter_project_files_with_content(exclude_tests=True):
        rel = os.path.relpath(path, roles_path.parent).replace(os.sep, "/")
        if rel.startswith("docs/") or rel.endswith(PROSE):
            continue
        parts = rel.split("/")
        is_yaml = rel.endswith((".yml", ".yaml"))
        if parts[0] != roles_path.name or parts[1] not in known:
            shared |= _named(text, bare=is_yaml)
            if is_yaml and parts[0] == "tasks":
                shared |= file_invocations(Path(path), known)[0]
        elif "/".join(parts[2:]) != ROLE_FILE_META_MAIN:
            by_role[parts[1]] |= _named(
                text, bare=is_yaml and parts[2] in BARE_VALUE_DIRS
            )
    return by_role, shared


def application_users(roles_path: Path, seeds: set[str]) -> set[str] | None:
    """
    Args:
        roles_path: the roles tree.
        seeds: changed roles without ``application_id``.

    Returns:
        Every application that reaches one of *seeds*, directly or over other
        roles without ``application_id``. ``None`` when a seed cannot be
        narrowed: code outside the roles tree names it or a role on its way
        to an application, so any deploy may run it, or no application
        reaches it at all.
    """
    known = role_names(str(roles_path))
    by_role, shared = _mentions(roles_path, known)
    edges = {
        name: named
        | role_invocations(str(roles_path), name)
        | _dependencies(roles_path, name)
        for name, named in by_role.items()
    }
    applications: set[str] = set()
    for seed in seeds:
        reached = _reaching(seed, edges, shared)
        if not reached:
            return None
        applications |= reached
    return applications


def _reaching(
    seed: str, edges: dict[str, set[str]], shared: set[str]
) -> set[str] | None:
    applications: set[str] = set()
    helpers = {seed}
    frontier = {seed}
    while frontier:
        if frontier & shared:
            return None
        users = {name for name, named in edges.items() if frontier & named}
        reached = {name for name in users if has_application_id(name)}
        applications |= reached
        frontier = users - reached - helpers
        helpers |= frontier
    return applications
