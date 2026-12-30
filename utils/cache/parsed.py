"""Share the parsed YAML files of the roles between the processes of a test run."""

from __future__ import annotations

import contextlib
import hashlib
import os
import pickle
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import ROLES_DIR

if TYPE_CHECKING:
    from collections.abc import Callable

FOLDER = "PARSED_YAML_FOLDER"
UNREADABLE = (
    AttributeError,
    EOFError,
    ImportError,
    IndexError,
    OSError,
    ValueError,
    pickle.UnpicklingError,
)


def _store(entry: Path, value: Any) -> None:
    """
    Args:
        entry: the file other processes look for.
        value: what it holds; readers never see a part of it.
    """
    with contextlib.suppress(AttributeError, OSError, pickle.PicklingError, TypeError):
        content = pickle.dumps(value)
        with tempfile.NamedTemporaryFile(dir=entry.parent, delete=False) as part:
            part.write(content)
        Path(part.name).replace(entry)


def _entry(key: tuple) -> Path | None:
    """
    Args:
        key: what the value depends on.

    Returns:
        Where the processes of this run share the value, ``None`` when the
        environment names no folder.
    """
    folder = os.environ.get(FOLDER)
    if not folder:
        return None
    return Path(folder) / hashlib.sha256(repr(key).encode()).hexdigest()


def shared(key: tuple, build: Callable[[], Any]) -> Any:
    """
    Args:
        key: everything the value depends on.
        build: makes the value; it holds no credential, because it reaches a disk.

    Returns:
        The value another process of this run stored under the key, else the one
        of ``build``.
    """
    entry = _entry(key)
    if entry is None:
        return build()
    try:
        return pickle.loads(entry.read_bytes())  # noqa: S301 - the folder has mode 0700 and belongs to this test run
    except UNREADABLE:
        value = build()
    _store(entry, value)
    return value


def _of_a_role(signature: tuple[str, int, int]) -> bool:
    """
    Args:
        signature: resolved path, modification time and size of the file.

    Returns:
        Whether the file is shared. Only files of the roles are, because an
        inventory below the checkout holds credentials.
    """
    return signature[0].startswith(f"{ROLES_DIR}{os.sep}")


def forget_docs(signature: tuple[str, int, int], loader: str) -> None:
    """
    Args:
        signature: resolved path, modification time and size of the file.
        loader: the name of the loader whose documents are dropped.
    """
    entry = _entry((loader, signature))
    if entry is not None:
        entry.unlink(missing_ok=True)


def shared_docs(
    signature: tuple[str, int, int], loader: str, parse: Callable[[], list[Any]]
) -> list[Any]:
    """
    Args:
        signature: resolved path, modification time and size of the file.
        loader: the name of the loader, because each one builds other values.
        parse: parses the file.

    Returns:
        The documents of the file.
    """
    if not _of_a_role(signature):
        return parse()
    return shared((loader, signature), parse)
