from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from cli.contributing.tests.relocate.plan import deepen, depth, moves, retargeter
from utils.cache import PROJECT_ROOT
from utils.cache.files import repository_files
from utils.tests.layout import HISTORY, KEEP_MARKER

if TYPE_CHECKING:
    from pathlib import Path


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")  # nocheck: cache-read
    except (UnicodeDecodeError, IsADirectoryError):
        return None


def _prune(directory: Path) -> None:
    while directory != PROJECT_ROOT and not any(directory.iterdir()):
        directory.rmdir()
        directory = directory.parent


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
    rels = repository_files(untracked=False)
    roles = frozenset(
        entry.name for entry in (PROJECT_ROOT / "roles").iterdir() if entry.is_dir()
    )
    plan = moves(rels, roles)
    if not args.apply:
        for old, new in sorted(plan.items()):
            print(f"{old} -> {new}")
        print(f"{len(plan)} files to move")
        return 0
    for old, new in sorted(plan.items()):
        source, target = PROJECT_ROOT / old, PROJECT_ROOT / new
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)
        _prune(source.parent)
        text = _text(target)
        if text is not None:
            deeper = deepen(text, target.suffix, depth(old, new))
            if deeper != text:
                target.write_text(deeper, encoding="utf-8")
    moved = set(plan.values())
    rewrite = retargeter(roles)
    for rel in repository_files():
        if rel.startswith(HISTORY):
            continue
        path = PROJECT_ROOT / rel
        text = _text(path) if path.is_file() else None
        if text is None or KEEP_MARKER in text:
            continue
        rewritten = rewrite(text)
        if rewritten != text:
            path.write_text(rewritten, encoding="utf-8")
    print(f"moved {len(moved)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
