from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.digests import COMMIT
from utils.git_refspec import REF_COMMIT_KEY
from utils.update import rolling

if TYPE_CHECKING:
    from collections.abc import Callable
    from concurrent.futures import Executor
    from pathlib import Path

    from utils.update.repository import RepositoryRefEntry

REF_KEY = "ref"

_REF_VALUE_RE = re.compile(
    rf"^(?P<prefix>\s*(?:{REF_KEY}|{REF_COMMIT_KEY})\s*:\s*)"
    r"(?P<quote>[\"']?)(?P<value>[^\"'#\s]+)(?P=quote)"
    r"(?P<suffix>\s*(?:#.*)?)$"
)


def declaration_lines(lines: list[str], key: str) -> list[tuple[int, str]]:
    """Args:
        lines: the lines of one declaration file.
        key: ``ref`` or ``ref_commit``.

    Returns:
        ``(1-indexed line number, value)`` per *key* declaration.
    """
    out: list[tuple[int, str]] = []
    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped.startswith((f"{key}:", f"{key} :")):
            continue
        value = stripped.split(":", 1)[1].split("#", 1)[0].strip().strip("'\"")
        if value:
            out.append((index, value))
    return out


def line_index(lines: list[str], key: str) -> dict[str, list[int]]:
    """Args:
        lines: the lines of one declaration file.
        key: ``ref`` or ``ref_commit``.

    Returns:
        ``{value: [1-indexed line number, ...]}`` of *key* in file order.
    """
    index: dict[str, list[int]] = {}
    for line_no, value in declaration_lines(lines, key):
        index.setdefault(value, []).append(line_no)
    return index


def claim_line(index: dict[str, list[int]], value: object) -> int | None:
    """Args:
        index: :func:`line_index` of one key, consumed in walk order.
        value: the walked value, ``None`` when the entity declares none.

    Returns:
        The first line declaring *value*, removed from *index*; ``None`` when
        no line declares it.
    """
    lines = index.get(str(value))
    return lines.pop(0) if lines else None


def update_config_refs(config_path: Path, line_to_new_ref: dict[int, str]) -> bool:
    """Args:
        config_path: the declaration file whose ``ref`` or ``ref_commit``
            lines are rewritten in place.
        line_to_new_ref: new value per 1-indexed line number.

    Returns:
        Whether the file changed.
    """
    text = config_path.read_text(  # nocheck: cache-read — read-then-write of the same file; cached read would go stale
        encoding="utf-8"
    )
    lines = text.splitlines(keepends=True)
    changed = False
    dropped: set[int] = set()
    for line_no, new_ref in line_to_new_ref.items():
        idx = line_no - 1
        if 0 <= idx < len(lines) and _rewrite_ref_line(lines, idx, new_ref, dropped):
            changed = True

    if changed:
        kept = (line for idx, line in enumerate(lines) if idx not in dropped)
        config_path.write_text("".join(kept), encoding="utf-8")
    return changed


def _rewrite_ref_line(
    lines: list[str], idx: int, new_ref: str, dropped: set[int]
) -> bool:
    """Args:
        lines: the file's lines with their line breaks, edited in place.
        idx: 0-based index of the ``ref`` or ``ref_commit`` line to rewrite.
        new_ref: the value the line moves to.
        dropped: indexes of marker-only lines to delete, extended in place.

    Returns:
        Whether the line changed.
    """
    match = _REF_VALUE_RE.match(lines[idx].rstrip("\n"))
    if match is None or match.group("value") == new_ref:
        return False
    quote = match.group("quote")
    suffix = match.group("suffix")
    if COMMIT.fullmatch(match.group("value")) and not COMMIT.fullmatch(new_ref):
        suffix = rolling.drop_marker(suffix)
        dropped |= _retire_marker_above(lines, idx)
    rebuilt = f"{match.group('prefix')}{quote}{new_ref}{quote}{suffix}"
    if lines[idx].endswith("\n"):
        rebuilt += "\n"
    lines[idx] = rebuilt
    return True


def _retire_marker_above(lines: list[str], idx: int) -> set[int]:
    """Args:
        lines: the file's lines with their line breaks, edited in place.
        idx: 0-based index of a ``ref`` line that moved to a release.

    Returns:
        The index of the nearest non-empty line above when it held nothing
        but the rolling marker and must go, else nothing. Only a comment line
        is edited: a data line's marker declares that line's own pin too.
    """
    above = idx - 1
    while above >= 0 and not lines[above].strip():
        above -= 1
    if above < 0 or not lines[above].lstrip().startswith("#"):
        return set()
    body = lines[above].rstrip("\n")
    retired = rolling.drop_marker(body)
    if retired == body:
        return set()
    if not retired.strip():
        return {above}
    lines[above] = retired + lines[above][len(body) :]
    return set()


def bind_commits(
    targets: list[tuple[RepositoryRefEntry, str]],
    tag_commits: Callable[[str], dict[str, str]],
    pool: Executor,
) -> list[tuple[RepositoryRefEntry, str, str | None]]:
    """Args:
        targets: ``(entry, new ref)`` of every entry that moves.
        tag_commits: ``{tag: peeled commit}`` lookup of one repository.
        pool: runs one lookup per repository with a bound entry.

    Returns:
        ``(entry, new ref, commit)``, the commit ``None`` for an unbound
        entry; a bound entry whose new commit cannot be read is dropped.
    """
    repos = sorted({entry.repository for entry, _ in targets if entry.commit_line})
    commits = dict(zip(repos, pool.map(tag_commits, repos), strict=True))
    moves: list[tuple[RepositoryRefEntry, str, str | None]] = []
    for entry, target in targets:
        commit = commits[entry.repository].get(target) if entry.commit_line else None
        if entry.commit_line and not commit:
            continue
        moves.append((entry, target, commit))
    return moves
