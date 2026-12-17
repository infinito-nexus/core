from __future__ import annotations

import fcntl
from typing import TYPE_CHECKING

from utils.roles.custom import is_external

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

GITDIR_PREFIX = "gitdir: "
_UNDECODED = "surrogateescape"


def _read(path: Path) -> str:
    with path.open(encoding="utf-8", errors=_UNDECODED) as handle:
        return handle.read()


def common_git_dir(checkout: Path) -> Path | None:
    """Args:
        checkout: the core checkout whose ``roles/`` the pull fills.

    Returns:
        The Git directory whose ``info/exclude`` covers *checkout*:
        ``<checkout>/.git``, or the common Git directory of a linked
        worktree; ``None`` without a ``.git``, and for a ``.git`` file whose
        ``gitdir`` or ``commondir`` names no existing directory, as in a
        container that mounts the worktree without its main checkout.
    """
    dot_git = checkout / ".git"
    if dot_git.is_dir():
        return dot_git
    if not dot_git.is_file():
        return None
    pointer = _read(dot_git).strip()
    if not pointer.startswith(GITDIR_PREFIX):
        return None
    git_dir = (checkout / pointer[len(GITDIR_PREFIX) :]).resolve()
    if not git_dir.is_dir():
        return None
    commondir = git_dir / "commondir"
    if commondir.is_file():
        git_dir = (git_dir / _read(commondir).strip()).resolve()
    return git_dir if git_dir.is_dir() else None


def exclude_file(checkout: Path) -> Path | None:
    """Args:
        checkout: the core checkout whose ``roles/`` the pull fills.

    Returns:
        The ``info/exclude`` Git reads for *checkout*, or ``None`` when
        :func:`common_git_dir` finds no Git directory.
    """
    common = common_git_dir(checkout)
    return None if common is None else common / "info" / "exclude"


def sharing_checkouts(common: Path) -> list[Path]:
    """Args:
        common: a common Git directory.

    Returns:
        Every working tree that reads ``common/info/exclude``: the main
        checkout of a non-bare repository and every linked worktree Git
        registered under ``common/worktrees``.
    """
    found = [common.parent] if common.name == ".git" else []
    worktrees = common / "worktrees"
    if worktrees.is_dir():
        for entry in sorted(worktrees.iterdir()):
            pointer = entry / "gitdir"
            if pointer.is_file():
                found.append((entry / _read(pointer).strip()).resolve().parent)
    return found


def exclude_line(roles_dir: Path, name: str) -> str:
    """Args:
        roles_dir: the ``roles/`` directory directly under the checkout.
        name: a placed role directory.

    Returns:
        The anchored pattern that ignores ``roles/<name>/``.
    """
    return f"/{roles_dir.name}/{name}/"


def update_exclude(
    roles_dir: Path, added: Iterable[str], removed: Iterable[str]
) -> None:
    """
    Args:
        roles_dir: the ``roles/`` directory directly under the checkout.
        added: roles whose exclude line must be present.
        removed: roles whose exclude line goes, unless a checkout sharing
            the exclude file still holds the role with its pull marker.
    """
    common = common_git_dir(roles_dir.parent)
    if common is None:
        return
    path = common / "info" / "exclude"
    wanted = [exclude_line(roles_dir, name) for name in added]
    dropped = _dropped(roles_dir, removed, sharing_checkouts(common)) - set(wanted)
    text = _read(path) if path.is_file() else ""
    if _rewritten(text, wanted, dropped) is None:
        return
    path.parent.mkdir(exist_ok=True)
    with path.open("a+", encoding="utf-8", errors=_UNDECODED, newline="") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.seek(0)
        rewritten = _rewritten(handle.read(), wanted, dropped)
        if rewritten is not None:
            handle.seek(0)
            handle.truncate()
            handle.write(rewritten)


def _dropped(
    roles_dir: Path, removed: Iterable[str], checkouts: list[Path]
) -> set[str]:
    return {
        exclude_line(roles_dir, name)
        for name in removed
        if not any(
            is_external(checkout / roles_dir.name / name) for checkout in checkouts
        )
    }


def _bare(line: str) -> str:
    return line.rstrip("\r\n")


def _rewritten(text: str, wanted: list[str], dropped: set[str]) -> str | None:
    lines = text.splitlines(keepends=True)
    present = {_bare(line) for line in lines}
    missing = [line for line in dict.fromkeys(wanted) if line not in present]
    kept = [line for line in lines if _bare(line) not in dropped]
    if not missing and len(kept) == len(lines):
        return None
    return "".join([*_terminated(kept), *(f"{line}\n" for line in missing)])


def _terminated(lines: list[str]) -> list[str]:
    if lines and not lines[-1].endswith("\n"):
        return [*lines[:-1], f"{lines[-1]}\n"]
    return lines
