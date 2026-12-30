"""Start ansible-lint with its two quadratic file scans replaced by linear ones."""

from __future__ import annotations

import hashlib
import inspect
import runpy
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.annotations.message import warning

if TYPE_CHECKING:
    from collections.abc import Callable

# Exception: a new ansible-lint has another digest; compare its functions with the stand-ins below before entering it.
VERIFIED = "1c6316f5e1dbed25650f8ea1067630ca99875dd6c50901c4ed03725512245dba"


def source_digest(file_utils: Any, runner: Any, utils: Any) -> str:
    """
    Args:
        file_utils: the ``ansiblelint.file_utils`` module.
        runner: the ``ansiblelint.runner`` module.
        utils: the ``ansiblelint.utils`` module.

    Returns:
        The sha256 of the replaced functions and of what their equivalence
        rests on: how the first lintables are collected, how a lintable is
        built, named and compared, and how a role directory is found.
    """
    digest = hashlib.sha256()
    for part in (
        file_utils.expand_dirs_in_lintables,
        file_utils.path_is_inside,
        file_utils.find_role_dir,
        file_utils.kind_from_path,
        file_utils.normpath_path,
        file_utils.Lintable.__init__,
        file_utils.Lintable.__eq__,
        file_utils.Lintable.__hash__,
        file_utils.Lintable._guess_kind,
        runner.Runner.__init__,
        utils.extend_with_roles,
        utils.get_lintables,
    ):
        digest.update(inspect.getsource(part).encode())
    return digest.hexdigest()


def expand_dirs(file_utils: Any) -> Callable[[set[Any]], None]:
    """
    Args:
        file_utils: the ``ansiblelint.file_utils`` module.

    Returns:
        A stand-in for its ``expand_dirs_in_lintables`` that resolves each
        file once and looks its parents up in the set of directories.
    """

    def expand(lintables: set[Any]) -> None:
        directories = {item.path.resolve() for item in lintables if item.path.is_dir()}
        if not directories:
            return
        held = {item.name for item in lintables}
        before = len(lintables)
        root = Path.cwd()
        for filename in file_utils.discover_lintables(file_utils.options):
            resolved = Path(filename).resolve()
            if directories.isdisjoint((resolved, *resolved.parents)):
                continue
            if filename in held and resolved == root / filename:
                continue
            lintables.add(file_utils.Lintable(filename))
        added = len(lintables) - before
        if added:
            file_utils._logger.warning(
                "the given directories hold %d more file(s), which are linted "
                "too; `exclude_paths` in .ansible-lint leaves files out",
                added,
            )

    return expand


def extend_roles(file_utils: Any) -> Callable[[list[Any]], None]:
    """
    Args:
        file_utils: the ``ansiblelint.file_utils`` module.

    Returns:
        A stand-in for ``ansiblelint.utils.extend_with_roles`` that judges
        each role directory once and looks it up in a set.
    """

    def extend(lintables: list[Any]) -> None:
        held = {item.name for item in lintables if item.kind == "role"}
        judged = {None}
        for directory in (file_utils.find_role_dir(item.path) for item in lintables):
            if directory in judged:
                continue
            judged.add(directory)
            role = file_utils.Lintable(directory)
            if role.kind == "role" and role.name not in held:
                held.add(role.name)
                lintables.append(role)

    return extend


def install() -> str:
    """
    Returns:
        Empty once the linear scans are in place, else what this ansible-lint
        has in place of the verified source.
    """
    try:
        from ansiblelint import file_utils, runner, utils

        digest = source_digest(file_utils, runner, utils)
    except (AttributeError, ImportError, OSError, TypeError) as error:
        return str(error)
    if digest != VERIFIED:
        return f"digest {digest}"
    expand = expand_dirs(file_utils)
    extend = extend_roles(file_utils)
    file_utils.expand_dirs_in_lintables = expand
    runner.expand_dirs_in_lintables = expand
    utils.extend_with_roles = extend
    runner.extend_with_roles = extend
    return ""


def main(argv: list[str]) -> None:
    """
    Args:
        argv: the path of the ansible-lint console script, then its arguments.
    """
    script = argv[0]
    sys.argv = list(argv)
    sys.path[0] = str(Path(script).resolve().parent)
    unknown = install()
    if unknown:
        warning(
            "this version is not verified, so it lints with its original, slower "
            f"file scans ({unknown})",
            title="ansible-lint",
            file=str(Path(__file__).resolve().relative_to(PROJECT_ROOT)),
        )
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1:])
