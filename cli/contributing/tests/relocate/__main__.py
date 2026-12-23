from __future__ import annotations

import argparse
import os
import subprocess
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from cli.contributing.tests.relocate.plan import deepen, depth, moves, retargeter
from utils.cache import PROJECT_ROOT
from utils.cache.files import repository_files
from utils.tests.layout import HISTORY, KEEP_MARKER

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=PROJECT_ROOT, check=True, stdout=subprocess.PIPE, text=True
    ).stdout


def _exists(rel: str) -> bool:
    return os.path.lexists(PROJECT_ROOT / rel)


def _prune(directory: Path) -> None:
    while directory != PROJECT_ROOT and not any(directory.iterdir()):
        directory.rmdir()
        directory = directory.parent


def _edit(rel: str, change: Callable[[str], str], *, write: bool) -> bool:
    """
    Args:
        rel: a repository-relative POSIX path; one that holds no UTF-8 text
            is left alone.
        change: maps the text of that file to the new text.
        write: False leaves the file as it is.

    Returns:
        whether the text changes.
    """
    path = PROJECT_ROOT / rel
    if not path.is_file():
        return False
    try:
        text = path.read_text(encoding="utf-8")  # nocheck: cache-read
    except UnicodeDecodeError:
        return False
    changed = change(text)
    if changed == text:
        return False
    if write:
        path.write_text(changed, encoding="utf-8")
    return True


def _retarget(rels: Iterable[str], roles: frozenset[str], *, write: bool) -> set[str]:
    """
    Args:
        rels: the files to search. The requirement history and a file with the
            keep marker stay as they are.
        roles: the directory names under ``roles/``.
        write: False only finds the files.

    Returns:
        the paths of the files that name an old test directory.
    """
    rewrite = retargeter(roles)

    def change(text: str) -> str:
        return text if KEEP_MARKER in text else rewrite(text)

    return {
        rel
        for rel in rels
        if not rel.startswith(HISTORY) and _edit(rel, change, write=write)
    }


def _move(plan: dict[str, str]) -> set[str]:
    """
    Args:
        plan: every old path mapped to its free new one. ``git mv -k`` moves a
            tracked file and skips any other, which is renamed: an untracked
            test, or one of a pulled role git ignores. The climbs of a file to
            the repository root grow before the next file moves, so a run that
            stops halfway leaves at most the file it stopped at pointing at
            the wrong folder.

    Returns:
        the new paths whose text changed.
    """
    edited = set()
    for old, new in sorted(plan.items()):
        (PROJECT_ROOT / new).parent.mkdir(parents=True, exist_ok=True)
        _git("mv", "-k", "--", old, new)
        if _exists(old):
            (PROJECT_ROOT / old).rename(PROJECT_ROOT / new)
        deeper = partial(deepen, suffix=Path(new).suffix, delta=depth(old, new))
        if _edit(new, deeper, write=True):
            edited.add(new)
    for folder in sorted({old.rpartition("/")[0] for old in plan}):
        _prune(PROJECT_ROOT / folder)
    return edited


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing tests relocate",
        description=(
            "Move every single-role test from its old location under tests/ or "
            "roles/<role>/files/{playwright,test}/ to "
            "roles/<role>/tests/<kind>/<language>/, lengthen the repository-root "
            "climbs of tests that moved deeper, and rewrite every reference to an "
            "old test directory outside the requirement history. Prints the plan "
            "without --apply."
        ),
    )
    parser.add_argument(
        "--apply", action="store_true", help="move and rewrite the files"
    )
    args = parser.parse_args(argv)
    roles = frozenset(
        entry.name for entry in (PROJECT_ROOT / "roles").iterdir() if entry.is_dir()
    )
    rels = repository_files()
    plan = moves(rels, roles, _exists)
    for old, new in sorted(plan.items()):
        print(f"{old} -> {new}")
    if not args.apply:
        stale = _retarget(rels, roles, write=False)
        for rel in sorted(stale):
            print(f"names an old directory: {rel}")
        print(f"{len(plan)} files to move, {len(stale)} files name an old directory")
        return 0
    if _git("ls-files", "--unmerged"):
        parser.error("git lists unmerged files: resolve and stage them first")
    edited = _move(plan)
    edited |= _retarget({*rels, *plan.values()} - plan.keys(), roles, write=True)
    for rel in sorted(edited):
        print(f"edited {rel}")
    print(
        f"moved {len(plan)} files, edited {len(edited)}: review them with "
        "git status and git diff, then stage them"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
