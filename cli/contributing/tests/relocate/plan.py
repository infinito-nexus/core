from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.tests.layout import LANGUAGES, misplaced, old_reference, role_local

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

_PARENTS = re.compile(r"(Path\(__file__\)(?:\.resolve\(\))?\.parents\[)(\d+)(\])")
_PHP_DIRNAME = re.compile(r"(dirname\(__DIR__,\s*)(\d+)(\))")
_JS_DIRNAME = re.compile(r"""(__dirname,\s*["'])((?:\.\./)+|\.\.)""")
_MD_LINK = re.compile(r"(\]\()((?:\.\./)+)")
_UP = "../"  # nocheck: project-root-import


class CollisionError(ValueError):
    """Two tests would land on one path, or a test on an existing file."""


def moves(
    rels: Iterable[str], roles: frozenset[str], exists: Callable[[str], bool]
) -> dict[str, str]:
    """
    Args:
        rels: every repository-relative POSIX path a test may move from.
        roles: the directory names under ``roles/``.
        exists: tells whether a path is taken, ignored files included.

    Returns:
        each single-role test at an old location mapped to its role-local
        path.

    Raises:
        CollisionError: two sources share a target, or a target exists
            already.
    """
    plan = misplaced(rels, roles)
    targets: dict[str, str] = {}
    clashes = []
    for old, new in sorted(plan.items()):
        if new in targets:
            clashes.append(f"{targets[new]} and {old} -> {new}")
        elif exists(new):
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
        return _JS_DIRNAME.sub(lambda m: m[1] + _UP * delta + m[2], text)
    if suffix == ".md":
        return _MD_LINK.sub(lambda m: m[1] + _UP * delta + m[2], text)
    return text


def retargeter(roles: frozenset[str]) -> Callable[[str], str]:
    """
    Args:
        roles: the directory names under ``roles/``.

    Returns:
        a function that rewrites every spelling of an old test directory in a
        text to its role-local one, by :func:`utils.tests.layout.old_reference`.
    """
    pattern = old_reference(roles)
    return lambda text: pattern.sub(role_local, text)
