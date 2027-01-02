"""Share the role defaults between the plays of a test run."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache import ROLES_DIR
from utils.cache.forks import REPORTS
from utils.cache.parsed import FOLDER, shared
from utils.roles.categories import categories_file
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def _yaml_files(folder: str) -> Iterator[tuple[str, int, int]]:
    """
    Args:
        folder: the folder to search, with everything below it.

    Yields:
        Path, modification time and size of each YAML file.
    """
    with os.scandir(folder) as entries:
        for entry in entries:
            with contextlib.suppress(FileNotFoundError):
                if entry.is_dir():
                    yield from _yaml_files(entry.path)
                elif entry.name.endswith(".yml"):
                    state = entry.stat()
                    yield entry.path, state.st_mtime_ns, state.st_size


def sources(roles_dir: Path) -> list[tuple[str, int, int]]:
    """
    Args:
        roles_dir: the folder of the roles.

    Returns:
        Path, modification time and size of every file the defaults are built
        from.
    """
    found = []
    entity_names = [role / ROLE_FILE_VARS_MAIN for role in roles_dir.iterdir()]
    for path in (categories_file(), *entity_names):
        with contextlib.suppress(FileNotFoundError, NotADirectoryError):
            state = Path(path).stat()
            found.append((str(path), state.st_mtime_ns, state.st_size))
    for role in roles_dir.iterdir():
        with contextlib.suppress(FileNotFoundError, NotADirectoryError):
            found.extend(_yaml_files(f"{role}/meta"))
    return sorted(found)


def shared_defaults(
    roles_dir: Path, build: Callable[[Path], dict[str, Any]]
) -> dict[str, Any]:
    """
    Args:
        roles_dir: the folder of the roles.
        build: builds the defaults of the roles in that folder.

    Returns:
        The defaults another play of this test run built, else those of
        ``build``.
    """
    in_a_play = REPORTS.parent is not None and FOLDER in os.environ
    if not in_a_play or roles_dir != ROLES_DIR:
        return build(roles_dir)
    return shared(("defaults", sources(roles_dir)), lambda: build(roles_dir))
