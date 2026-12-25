from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path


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
        The file ansible-playbook makes of ANSIBLE_LOG_PATH, as an absolute path.
    """
    named = os.path.expandvars(os.environ.get("ANSIBLE_LOG_PATH") or default_log_path())
    return os.path.normpath(Path(repo_root).absolute() / Path(named).expanduser())


def open_private_log(path: str) -> int:
    """Create the log of a deploy for its owner alone and return its size so far.

    Args:
        path: the file ansible-playbook appends to. Only a file this account owns under one name is accepted, or a device such as /dev/null, whose mode stays.

    Returns:
        The number of bytes earlier runs left in the file.
    """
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
