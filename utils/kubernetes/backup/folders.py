from __future__ import annotations

import errno
import os
import re
import stat
from contextlib import suppress
from pathlib import Path

from utils.kubernetes.backup.errors import BackupError

PRIVATE = 0o700
LISTED = 0o750


def private_folder(path: Path) -> Path:
    """
    Args:
        path: a folder that only the caller may enter.

    Returns:
        The folder. Its parents get the same rights when they are missing.
    """
    if not path.parent.is_dir():
        private_folder(path.parent)
    path.mkdir(exist_ok=True)
    path.chmod(PRIVATE)
    return path


def open_folder(
    name: str | Path, outer: int | None = None, place: Path | None = None
) -> int:
    """
    Args:
        name: a folder.
        outer: the open folder that holds it.
        place: the whole path, for a message.

    Returns:
        The folder, open. Whoever may rename it meanwhile changes nothing for
        the one who holds it.

    Raises:
        BackupError: it is missing, or a link stands in its place.
    """
    kind = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        return os.open(name, kind, dir_fd=outer)
    except OSError as exc:
        is_other = exc.errno in (errno.ENOTDIR, errno.ELOOP)
        reason = (
            "a file, or a link, which is not followed" if is_other else exc.strerror
        )
        raise BackupError(f"{place or name} is no folder: {reason}") from exc


def is_own(state: os.stat_result) -> bool:
    """
    Args:
        state: what the disk says about a path.

    Returns:
        Whether it is a folder of this account that no other one may fill.
    """
    others = stat.S_IWGRP | stat.S_IWOTH
    is_mine = state.st_uid == os.geteuid() and not state.st_mode & others
    return stat.S_ISDIR(state.st_mode) and is_mine


def open_own(
    name: str | Path, outer: int | None = None, place: Path | None = None
) -> int:
    """
    Args:
        name: a folder.
        outer: the open folder that holds it.
        place: the whole path, for a message.

    Returns:
        What ``open_folder`` returns.

    Raises:
        BackupError: another account could have filled it.
    """
    handle = open_folder(name, outer, place)
    if not is_own(os.fstat(handle)):
        os.close(handle)
        raise BackupError(
            f"{place or name} belongs to another account, or one may fill it"
        )
    return handle


def open_safe(path: Path) -> int:
    """
    Args:
        path: a folder, named from the top of the disk.

    Returns:
        What ``open_folder`` returns. No other account but root can put
        something else in its place or in the place of what it holds.

    Raises:
        BackupError: another account could, in this folder or in one above it,
            or one of them is a link.
    """
    if path == path.parent:
        handle = open_folder(path)
    else:
        outer = open_safe(path.parent)
        try:
            handle = open_folder(path.name, outer, path)
        finally:
            os.close(outer)
    state, top = os.fstat(handle), Path(path.anchor).stat()
    is_open = state.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    is_sticky = state.st_mode & stat.S_ISVTX
    if state.st_uid not in (os.geteuid(), top.st_uid) or (is_open and not is_sticky):
        os.close(handle)
        raise BackupError(f"another account may change what lies in {path}")
    return handle


def open_shared(name: str, outer: int, owner: os.stat_result) -> int:
    """
    Args:
        name: a folder that only its owner may enter.
        outer: the open folder that holds it.
        owner: who gets it when it is missing and made here.

    Returns:
        What ``open_folder`` returns.
    """
    try:
        os.mkdir(name, PRIVATE, dir_fd=outer)
    except FileExistsError:
        return open_folder(name, outer)
    handle = open_folder(name, outer)
    os.fchown(handle, owner.st_uid, owner.st_gid)
    return handle


def open_listed(name: str, outer: int, group: int) -> int:
    """
    Args:
        name: a folder that only the caller may change. It is made when
            missing.
        outer: the open folder that holds it.
        group: the group that may list it.

    Returns:
        What ``open_folder`` returns.

    Raises:
        BackupError: another account could have filled it, or it was made for
            something else.
    """
    with suppress(FileExistsError):
        os.mkdir(name, PRIVATE, dir_fd=outer)
    handle = open_own(name, outer)
    state = os.fstat(handle)
    is_listed = (state.st_gid, stat.S_IMODE(state.st_mode)) == (group, LISTED)
    if not is_listed and os.listdir(handle):
        os.close(handle)
        raise BackupError(f"{name} was not made for these backups")
    os.fchown(handle, os.geteuid(), group)
    os.fchmod(handle, LISTED)
    return handle


def way_to(handle: int) -> Path:
    """
    Args:
        handle: an open folder.

    Returns:
        A path that leads to it, also for a program this one starts, whatever
        stands at its old place.
    """
    return Path(f"/proc/{os.getpid()}/fd/{handle}")


def named(message: str) -> str:
    """
    Args:
        message: text for the administrator.

    Returns:
        The same with the place of each open folder instead of what ``way_to``
        gave.
    """

    def place(found: re.Match[str]) -> str:
        try:
            return str(Path(found[0]).readlink())
        except FileNotFoundError:
            return found[0]

    return re.sub(rf"/proc/{os.getpid()}/fd/\d+", place, message)
