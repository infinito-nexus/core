from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.tests.layout import LANGUAGES, misplaced

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

_PARENTS = re.compile(r"(Path\(__file__\)(?:\.resolve\(\))?\.parents\[)(\d+)(\])")
_PHP_DIRNAME = re.compile(r"(dirname\(__DIR__,\s*)(\d+)(\))")
_JS_DIRNAME = re.compile(r"""(__dirname,\s*["'])((?:\.\./)+|\.\.)""")


class CollisionError(ValueError):
    """Two tests would land on one path, or a test on an existing file."""


def moves(rels: Iterable[str], roles: frozenset[str]) -> dict[str, str]:
    """
    Args:
        rels: every tracked repository-relative POSIX path.
        roles: the directory names under ``roles/``.

    Returns:
        each single-role test at an old location mapped to its role-local
        path.

    Raises:
        CollisionError: two sources share a target, or a target is tracked
            already.
    """
    present = frozenset(rels)
    plan = misplaced(present, roles)
    targets: dict[str, str] = {}
    clashes = []
    for old, new in sorted(plan.items()):
        if new in targets:
            clashes.append(f"{targets[new]} and {old} -> {new}")
        elif new in present:
            clashes.append(f"{old} -> {new}, which exists")
        targets[new] = old
    if clashes:
        raise CollisionError("\n".join(clashes))
    return plan


def depth(old: str, new: str) -> int:
    """
    Args:
        old: the path before the move.
        new: the path after it.

    Returns:
        how many directory levels deeper ``new`` lies than ``old``.
    """
    return new.count("/") - old.count("/")


def deepen(text: str, suffix: str, delta: int) -> str:
    """
    Args:
        text: a moved file's content.
        suffix: its file suffix, for example ``.py``.
        delta: the levels it moved down, from :func:`depth`.

    Returns:
        the content with every climb to the repository root anchored at the
        file's own location lengthened by ``delta`` levels.
    """
    if delta == 0:
        return text
    if suffix in LANGUAGES["python"]:
        return _PARENTS.sub(lambda m: f"{m[1]}{int(m[2]) + delta}{m[3]}", text)
    if suffix in LANGUAGES["php"]:
        return _PHP_DIRNAME.sub(lambda m: f"{m[1]}{int(m[2]) + delta}{m[3]}", text)
    if suffix in LANGUAGES["javascript"]:
        return _JS_DIRNAME.sub(lambda m: m[1] + "../" * delta + m[2], text)
    return text


def retargeter(plan: Mapping[str, str]) -> Callable[[str], str]:
    """
    Args:
        plan: the moves of :func:`moves`.

    Returns:
        a function that rewrites every directory prefix of a moved test in a
        text to its role-local directory, longest prefix first.
    """
    pairs = dict(_prefixes(plan))
    if not pairs:
        return lambda text: text
    pattern = re.compile(
        "(" + "|".join(re.escape(old) for old in pairs) + r")(?=[/\s'\"`)\]:,]|$)",
        re.MULTILINE,
    )
    return lambda text: pattern.sub(lambda match: pairs[match[1]], text)


def _prefixes(plan: Mapping[str, str]) -> list[tuple[str, str]]:
    pairs: dict[str, str] = {}
    for old, new in plan.items():
        old_dirs, new_dirs = old.split("/"), new.split("/")
        while old_dirs and new_dirs and old_dirs[-1] == new_dirs[-1]:
            old_dirs.pop()
            new_dirs.pop()
        pairs["/".join(old_dirs)] = "/".join(new_dirs)
    return sorted(pairs.items(), key=lambda pair: len(pair[0]), reverse=True)
