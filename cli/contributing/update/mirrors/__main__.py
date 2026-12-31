from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from utils.mirrors import LISTS, listed
from utils.update import fetch
from utils.update.mirrors import official, refreshed

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

    from utils.update.mirrors import Get


def update(repo_root: Path, get: Get) -> None:
    """
    Args:
        repo_root: repository whose ``meta/mirrors/`` is updated.
        get: reads a URL.
    """
    entries = list(official(get))
    for name in LISTS.values():
        before = listed(repo_root / name)
        after = refreshed(before, entries, get)
        for old, new in zip(before, after, strict=True):
            if old != new:
                print(f"- {name}: {old.url} -> {new.url}")
        text = "".join(f"{' '.join(mirror).rstrip()}\n" for mirror in after)
        (repo_root / name).write_text(text, encoding="utf-8")


def main() -> None:
    argparse.ArgumentParser(
        description="Replace stale, slow or unofficial Ubuntu mirrors in meta/mirrors/."
    ).parse_args()
    update(PROJECT_ROOT, fetch.get)


if __name__ == "__main__":
    main()
