"""Offline discovery of the ``(repository, ref)`` pins in
``roles/*/meta/services.yml`` and ``roles/*/meta/addons/*.yml``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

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
    """One ``(repository, ref)`` declaration and the line its ``ref:`` sits on.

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


def located_refs(config_path: Path, entity_prefix: tuple[str, ...]) -> list[LocatedRef]:
    """Return every ``(repository, ref)`` declaration of one file whose
    ``ref:`` line is found, refs of equal value paired in file order.

    Args:
        config_path: YAML file to read.
        entity_prefix: path segments prepended to the entity path, so an
            addon's entries stay distinguishable from a service's.
    """
    data = load_yaml_any(str(config_path), default_if_missing=None)
    if not isinstance(data, dict):
        return []

    ref_line_index: dict[str, list[int]] = {}
    for line_no, ref_value in _ref_lines(read_text(str(config_path)).splitlines()):
        ref_line_index.setdefault(ref_value, []).append(line_no)

    located: list[LocatedRef] = []
    for entity_path, repo, ref, entity in _walk(data, entity_prefix):
        candidates = ref_line_index.get(ref) or []
        if candidates:
            located.append(
                LocatedRef(entity_path, repo, ref, entity, candidates.pop(0))
            )
    return located


def ref_moves(ref: str, entity: dict) -> bool:
    """Whether *ref* names something its upstream moves: no semver, or a
    semver-shaped branch.

    Args:
        ref: the pinned ref.
        entity: the mapping that declares it.
    """
    return not is_semver(ref) or entity.get(REF_KIND_KEY) == "branch"


def iter_declaration_files(
    repo_root: Path,
) -> Iterator[tuple[str, Path, tuple[str, ...]]]:
    """Yield ``(role, file, entity prefix)`` for every ``meta/services.yml``
    and ``meta/addons/*.yml`` of a maintained role.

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
