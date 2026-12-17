"""Log files of apps that write their events to a volume instead of stdout.

A volume entry in ``meta/volumes.yml`` lists them under ``log_files``, as glob
patterns relative to the volume's root. The host's Wazuh agent reads each one
from the volume's directory under Docker's root, labelled with the app's tag,
while the app's stdout keeps reaching Wazuh through journald; a file therefore
only holds events the app does not also write to stdout.
"""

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


def log_file_sources(roles_dir: Path, role: str) -> list[dict[str, str]]:
    """Return the log files a role declares on its volumes.

    Args:
        roles_dir: the directory holding every role.
        role: the role id.

    Returns:
        ``[{volume, pattern, rotate}]`` in file order: ``volume`` is the
        Docker volume's name (its ``name:``, else ``<entity>_<key>`` as
        compose names it), ``pattern`` a glob relative to the volume's root,
        ``rotate`` whether the host rotates the file (``log_rotate``)
        because the app does not.
    """
    return [
        {
            "volume": str(entry.get("name") or f"{entity_name(role)}_{key}"),
            "pattern": str(pattern),
            "rotate": entry.get(LOG_ROTATE_KEY) is True,
        }
        for key, entry in _volumes(roles_dir, role).items()
        if isinstance(entry, dict)
        for pattern in entry.get(LOG_FILES_KEY) or []
    ]


def log_file_errors(roles_dir: Path) -> list[str]:
    """Check every declared log file.

    Args:
        roles_dir: the directory holding every role.

    Returns:
        One message per ``log_files`` that is not a non-empty list of
        relative patterns on a ``type: volume`` entry; a pattern must not be
        absolute and must not climb out of the volume. ``log_rotate`` must be
        a boolean next to ``log_files``.
    """
    errors: list[str] = []
    for path in sorted(roles_dir.iterdir()):
        for key, entry in _volumes(roles_dir, path.name).items():
            if not isinstance(entry, dict):
                continue
            if LOG_ROTATE_KEY in entry and (
                LOG_FILES_KEY not in entry or not isinstance(entry[LOG_ROTATE_KEY], bool)
            ):
                errors.append(
                    f"{path.name}: volumes.{key}.{LOG_ROTATE_KEY} must be a boolean next to {LOG_FILES_KEY}"
                )
            if LOG_FILES_KEY not in entry:
                continue
            where = f"{path.name}: volumes.{key}.{LOG_FILES_KEY}"
            patterns = entry[LOG_FILES_KEY]
            if entry.get("type") != "volume":
                errors.append(f"{where} is only valid on a type: volume entry")
            if not isinstance(patterns, list) or not patterns:
                errors.append(f"{where} must be a non-empty list of patterns")
                continue
            for pattern in patterns:
                inside = posixpath.normpath(f"/volume/{pattern}").startswith("/volume/")
                if (
                    not isinstance(pattern, str)
                    or str(pattern).startswith("/")
                    or not inside
                ):
                    errors.append(
                        f"{where}: {pattern!r} must be a pattern inside the volume"
                    )
    return errors
