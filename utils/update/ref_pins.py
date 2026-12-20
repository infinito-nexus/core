from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import yaml

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.git_refspec import REF_KIND_KEY
from utils.roles.mapping import ROLE_DIR_META_ADDONS, ROLE_FILE_META_SERVICES
from utils.update.base import is_maintained, is_semver

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

NOCHECK_MARKER = "repository-version"


@dataclass(frozen=True)
class LocatedRef:
    """
    Args:
        entity_path: path segments of the declaring mapping.
        repository: the upstream repository.
        ref: the pinned ref.
        entity: the declaring mapping.
        line: 1-indexed line of the ``ref:`` key.
    """

    entity_path: tuple[str, ...]
    repository: str
    ref: str
    entity: dict
    line: int


def _walk(
    node, path: tuple[str, ...]
) -> Iterator[tuple[tuple[str, ...], str, str, dict]]:
    """Yield ``(entity_path, repository, ref, entity)`` for every dict in
    the tree that declares both keys with truthy string values."""
    if isinstance(node, dict):
        repo = node.get("repository")
        ref = node.get("ref")
        if isinstance(repo, str) and repo and isinstance(ref, str) and ref:
            yield (path, repo.strip(), ref.strip(), node)
        for key, value in node.items():
            if key in ("repository", "ref"):
                continue
            yield from _walk(value, (*path, str(key)))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            yield from _walk(item, (*path, f"[{index}]"))


def walk_repo_ref_pairs(
    node, path: tuple[str, ...]
) -> Iterator[tuple[tuple[str, ...], str, str]]:
    """Yield ``(entity_path, repository, ref)`` for every dict in the
    tree that declares both keys with truthy string values."""
    for entity_path, repo, ref, _entity in _walk(node, path):
        yield (entity_path, repo, ref)


def _ref_lines(lines: list[str]) -> list[tuple[int, str]]:
    """Return ``(1-indexed line number, ref value)`` for every `ref:`
    declaration in *lines*."""
    out: list[tuple[int, str]] = []
    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped.startswith(("ref:", "ref :")):
            continue
        try:
            _, value = stripped.split(":", 1)
        except ValueError:
            continue
        value = value.split("#", 1)[0].strip().strip("'\"")
        if value:
            out.append((index, value))
    return out


def suppressed_ref_lines(config_path: Path) -> set[int]:
    """Return 1-indexed line numbers of `ref:` declarations that carry
    a ``# nocheck: repository-version`` marker on the preceding line."""
    raw = read_text(str(config_path))
    lines = raw.splitlines()
    suppressed: set[int] = set()
    for line_no, _ref_value in _ref_lines(lines):
        if is_suppressed_at(lines, line_no, NOCHECK_MARKER):
            suppressed.add(line_no)
    return suppressed


def _ref_key_lines(
    node: yaml.Node, path: tuple[str, ...]
) -> Iterator[tuple[tuple[str, ...], int]]:
    """Args:
        node: a composed YAML node.
        path: path segments of *node*, built like :func:`_walk` builds them.

    Yields:
        ``(entity_path, 1-indexed line of its ref: key)`` for every mapping
        under *node* that has a ``ref`` key.
    """
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            if key.value == "ref":
                yield (path, key.start_mark.line + 1)
            elif key.value != "repository":
                yield from _ref_key_lines(value, (*path, str(key.value)))
    elif isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            yield from _ref_key_lines(item, (*path, f"[{index}]"))


def located_refs(config_path: Path, entity_prefix: tuple[str, ...]) -> list[LocatedRef]:
    """Args:
        config_path: YAML file to read.
        entity_prefix: path segments prepended to the entity path, so an
            addon's entries stay distinguishable from a service's.

    Returns:
        Every declaration, each with the line of its own ``ref:`` key.
    """
    data = load_yaml_any(str(config_path), default_if_missing=None)
    if not isinstance(data, dict):
        return []

    root = yaml.compose(read_text(str(config_path)), Loader=yaml.SafeLoader)
    lines = dict(_ref_key_lines(root, entity_prefix))
    return [
        LocatedRef(entity_path, repo, ref, entity, lines[entity_path])
        for entity_path, repo, ref, entity in _walk(data, entity_prefix)
        if entity_path in lines
    ]


def ref_moves(ref: str, entity: dict) -> bool:
    """
    Args:
        ref: the pinned ref.
        entity: the mapping that declares it.
    """
    return not is_semver(ref) or entity.get(REF_KIND_KEY) == "branch"


def iter_declaration_files(
    repo_root: Path,
) -> Iterator[tuple[str, Path, tuple[str, ...]]]:
    """
    Args:
        repo_root: repository root holding ``roles/``.
    """
    roles_root = repo_root / "roles"
    for role_dir in sorted(p for p in roles_root.iterdir() if p.is_dir()):
        if not is_maintained(roles_root, role_dir.name):
            continue
        services_path = role_dir / ROLE_FILE_META_SERVICES
        if services_path.is_file():
            yield role_dir.name, services_path, ()
        addons_dir = role_dir / ROLE_DIR_META_ADDONS
        if addons_dir.is_dir():
            for addon_path in sorted(addons_dir.glob("*.yml")):
                yield role_dir.name, addon_path, ("addons", addon_path.stem)
