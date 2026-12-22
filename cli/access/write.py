from __future__ import annotations

import contextlib
import os
from typing import TYPE_CHECKING, Any

from cli.administration.inventory.ruamel_io import (
    ensure_map,
    load_document,
    round_trip_yaml,
)
from utils.access.edge import APPLICATIONS_KEY, CLASSES_KEY, SOURCES_KEY
from utils.access.routes import CLASS, PATHS, ROUTES_KEY

from .model import AccessRefusedError, AccessState

if TYPE_CHECKING:
    from pathlib import Path


def apply_state(document: Any, before: AccessState, after: AccessState) -> bool:
    """
    Args:
        document: the parsed host_vars file, changed in place.
        before: the state read from the inventory.
        after: the state a verb produced.

    Returns:
        Whether the document changed.
    """
    changed = False
    if after.sources != before.sources:
        if after.sources:
            document[SOURCES_KEY] = {
                name: list(cidrs) for name, cidrs in after.sources.items()
            }
        else:
            document.pop(SOURCES_KEY, None)
        changed = True
    if after.classes != before.classes:
        document[CLASSES_KEY] = {
            name: list(members) for name, members in after.classes.items()
        }
        changed = True
    for role, overrides in after.routes.items():
        for name, klass in overrides.items():
            if before.routes.get(role, {}).get(name) == klass:
                continue
            paths = ensure_map(
                ensure_map(
                    ensure_map(ensure_map(document, APPLICATIONS_KEY), role), ROUTES_KEY
                ),
                PATHS,
            )
            ensure_map(paths, name)[CLASS] = klass
            changed = True
    return changed


def write_state(
    host_vars_dir: Path, hosts: list[str], before: AccessState, after: AccessState
) -> list[Path]:
    """
    Args:
        host_vars_dir: the directory holding one ``<host>.yml`` per host.
        hosts: the edge hosts.
        before: the state read from the inventory.
        after: the state a verb produced.

    Returns:
        The files written; a host whose value does not change is not written.

    Raises:
        AccessRefusedError: when a staging file, or a symlink in its place, is
            left beside any host's file; nothing is written then.
    """
    paths = [host_vars_dir / f"{host}.yml" for host in hosts]
    left = [str(staging(path)) for path in paths if os.path.lexists(staging(path))]
    if left:
        raise AccessRefusedError(
            f"{', '.join(left)} left from an earlier run; remove them and retry"
        )
    changed = []
    for path in paths:
        document = load_document(path)
        if apply_state(document, before, after):
            changed.append((path, document))
    for path, document in changed:
        replace_atomically(path, document)
    return [path for path, _ in changed]


def staging(path: Path) -> Path:
    """
    Args:
        path: the host_vars file.

    Returns:
        The staging file a write of ``path`` goes through.
    """
    return path.with_name(f".{path.name}.tmp")


def replace_atomically(path: Path, document: Any) -> None:
    """
    Args:
        path: the host_vars file.
        document: the document to write.

    Raises:
        AccessRefusedError: when a staging file of an earlier run is left
            beside the host_vars file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    status = path.stat() if path.exists() else None
    staged = staging(path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    try:
        handle = os.open(staged, flags, 0o600)
    except FileExistsError as error:
        raise AccessRefusedError(
            f"{staged} is left from an earlier run; remove it and retry"
        ) from error
    created = os.fstat(handle).st_ino
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            if status:
                if os.geteuid() == 0:
                    os.fchown(stream.fileno(), status.st_uid, status.st_gid)
                os.fchmod(stream.fileno(), status.st_mode & 0o7777)
            round_trip_yaml().dump(document, stream)
            stream.flush()
            os.fsync(stream.fileno())
        staged.replace(path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            if staged.lstat().st_ino == created:
                staged.unlink()
        raise
