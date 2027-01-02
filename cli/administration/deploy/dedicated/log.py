from __future__ import annotations

import contextlib
import grp
import os
import pwd
import stat
import tempfile
from pathlib import Path

from utils.cache.files import read_text

UID_MAP = Path("/proc/self/uid_map")
UNMAPPED_UID = Path("/proc/sys/fs/overflowuid")
ALL_ACCOUNTS = ["0", "0", "4294967295"]


def default_log_path() -> str:
    """
    Returns:
        The log of a deploy that names none, one file per account.
    """
    return str(Path(tempfile.gettempdir()) / f"infinito-deploy-{os.geteuid()}.log")


def log_path(repo_root: str) -> str:
    """
    Args:
        repo_root: the directory ansible-playbook starts in.

    Returns:
        The file ansible-playbook makes of ANSIBLE_LOG_PATH, as an absolute path. It replaces variables, so ansible-playbook gets the variable as it is and never this path.
    """
    start = os.path.realpath(repo_root)
    named = os.environ.get("ANSIBLE_LOG_PATH") or default_log_path()
    named = os.path.expandvars(named.replace("{{CWD}}", start))
    return os.path.normpath(Path(start) / Path(named).expanduser())


def _trusted_accounts() -> set[int]:
    """
    Returns:
        Root, this account and, inside a user namespace, the number the kernel shows for every account outside of it.
    """
    trusted = {0, os.geteuid()}
    if read_text(str(UID_MAP)).split() != ALL_ACCOUNTS:
        trusted.add(int(read_text(str(UNMAPPED_UID))))
    return trusted


def _members(gid: int) -> set[int]:
    names: list[str] = []
    with contextlib.suppress(KeyError):
        names = grp.getgrgid(gid).gr_mem
    return {
        account.pw_uid
        for account in pwd.getpwall()
        if account.pw_gid == gid or account.pw_name in names
    }


def _others_change(folder: Path, trusted: set[int]) -> bool:
    """
    Args:
        folder: an existing folder.
        trusted: the accounts that may change it.

    Returns:
        Whether any other account can replace what the folder holds.
    """
    held = folder.stat()
    if held.st_uid not in trusted:
        return True
    if held.st_mode & stat.S_ISVTX:
        return False
    if held.st_mode & stat.S_IWOTH:
        return True
    return bool(held.st_mode & stat.S_IWGRP) and not _members(held.st_gid) <= trusted


def _prepare_folder(folder: Path) -> None:
    """Create the folder of the log and what is missing above it for the owner alone.

    Args:
        folder: the folder of the log. It is refused when another account can replace what it or a folder above it holds.
    """
    missing = [part for part in (folder, *folder.parents) if not part.exists()]
    present = missing[-1].parent if missing else folder
    resolved = present.resolve()
    trusted = _trusted_accounts()
    for part in dict.fromkeys((present, *present.parents, resolved, *resolved.parents)):
        if _others_change(part, trusted):
            raise PermissionError(
                f"other accounts can replace files in {part}: set ANSIBLE_LOG_PATH to a file in a folder of your own"
            )
    for part in reversed(missing):
        part.mkdir(mode=0o700)


def open_private_log(path: str) -> int:
    """Create the log of a deploy for its owner alone and return its size so far.

    Args:
        path: the file ansible-playbook appends to. Only a file this account owns under one name is accepted, or a device such as /dev/null, whose mode stays.

    Returns:
        The number of bytes earlier runs left in the file.
    """
    _prepare_folder(Path(path).parent)
    handle = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK,
        0o600,
    )
    try:
        held = os.fstat(handle)
        if stat.S_ISCHR(held.st_mode):
            return 0
        if (stat.S_IFMT(held.st_mode), held.st_uid, held.st_nlink) != (
            stat.S_IFREG,
            os.geteuid(),
            1,
        ):
            raise PermissionError(
                f"{path} is no file of this account alone: remove it or set ANSIBLE_LOG_PATH to a file of your own"
            )
        os.fchmod(handle, 0o600)
        return held.st_size
    finally:
        os.close(handle)
