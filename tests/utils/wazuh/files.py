from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def now(path: Path) -> str:
    """
    Args:
        path: a file the program under test writes.

    Returns:
        What it holds now, past the cache of ``utils.cache.files``.
    """
    with path.open(encoding="utf-8") as file:
        return file.read()
