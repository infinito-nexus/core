from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

if TYPE_CHECKING:
    from pathlib import Path

LOG_FILES_KEY = "log_files"
LOG_ROTATE_KEY = "log_rotate"
HOST_LOG_FILES_KEY = "host_log_files"


def _volumes(roles_dir: Path, role: str) -> dict[str, Any]:
    data = load_yaml_any(
        str(roles_dir / role / ROLE_FILE_META_VOLUMES), default_if_missing={}
    )
    return data if isinstance(data, dict) else {}


def _volume_name(role: str, key: str, entry: dict[str, Any]) -> str:
    name = entry.get("name")
    return str(name) if name else f"{entity_name(role)}_{key}"


def log_file_sources(roles_dir: Path, role: str) -> list[dict[str, str]]:
    """
    Args:
        roles_dir: the directory holding every role.
        role: the role id.

    Returns:
        ``[{volume, pattern, rotate}]`` in file order, one per log file the
        role declares under ``log_files`` on a ``meta/volumes.yml`` entry, a
        file the app writes to a volume instead of stdout: ``volume`` is the
        Docker volume's name (its ``name:``, else ``<entity>_<key>`` as
        compose names it), ``pattern`` a glob relative to the volume's root,
        ``rotate`` whether the host rotates the file (``log_rotate``)
        because the app does not.
    """
    return [
        {
            "volume": _volume_name(role, key, entry),
            "pattern": str(pattern),
            "rotate": entry.get(LOG_ROTATE_KEY) is True,
        }
        for key, entry in _volumes(roles_dir, role).items()
        if isinstance(entry, dict) and LOG_FILES_KEY in entry
        for pattern in entry[LOG_FILES_KEY] or []
    ]


def _inside_volume(pattern: Any) -> bool:
    return (
        isinstance(pattern, str)
        and not pattern.startswith("/")
        and posixpath.normpath(f"/volume/{pattern}").startswith("/volume/")
    )


def _entry_errors(where: str, entry: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if LOG_ROTATE_KEY in entry and (
        LOG_FILES_KEY not in entry or not isinstance(entry[LOG_ROTATE_KEY], bool)
    ):
        errors.append(
            f"{where}.{LOG_ROTATE_KEY} must be a boolean next to {LOG_FILES_KEY}"
        )
    if LOG_FILES_KEY not in entry:
        return errors
    where = f"{where}.{LOG_FILES_KEY}"
    patterns = entry[LOG_FILES_KEY]
    if entry.get("type") != "volume":
        errors.append(f"{where} is only valid on a type: volume entry")
    if not isinstance(patterns, list) or not patterns:
        return [*errors, f"{where} must be a non-empty list of patterns"]
    return errors + [
        f"{where}: {pattern!r} must be a pattern inside the volume"
        for pattern in patterns
        if not _inside_volume(pattern)
    ]


def log_file_errors(roles_dir: Path) -> list[str]:
    """
    Args:
        roles_dir: the directory holding every role.

    Returns:
        One message per ``log_files`` that is not a non-empty list of
        relative patterns on a ``type: volume`` entry; a pattern must not be
        absolute and must not climb out of the volume. ``log_rotate`` must be
        a boolean next to ``log_files``.
    """
    return [
        error
        for path in sorted(roles_dir.iterdir())
        for key, entry in _volumes(roles_dir, path.name).items()
        if isinstance(entry, dict)
        for error in _entry_errors(f"{path.name}: volumes.{key}", entry)
    ]
