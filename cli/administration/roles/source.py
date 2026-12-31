"""Check the source of a custom role and stage its content."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from cli.contributing.role.repository.pin import PIN_FILE
from utils.cache.files import read_text
from utils.roles.custom import MANIFEST_FILE, CustomRoleError, manifest_version

from .fork import core_release

if TYPE_CHECKING:
    from collections.abc import Callable

    from .declaration import Source


class Staged(NamedTuple):
    """What :func:`stage` copied.

    Args:
        provenance: the source and, for a pinned version, the resolved commit.
        version: the semver the source repository's manifests declare at
            that commit (or in the local checkout); empty for none.
        commit: the full SHA a pinned version resolved to; empty for a
            local source.
        core: the core release the ``infinito.yml`` of a fork names; empty
            for none and for every source that is no fork.
    """

    provenance: str
    version: str
    commit: str
    core: str


_COPY_IGNORE = shutil.ignore_patterns(".git", ".claude", "__pycache__")
_RETRY_PAUSES = (5, 15)
_DROPPED_ENV = frozenset(
    {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_ASKPASS",
        "GIT_COMMON_DIR",
        "GIT_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_WORK_TREE",
        "SSH_ASKPASS",
    }
)


def check(group: str, source: Source, placements: list[Path], roles_dir: Path) -> None:
    """Refuse a source before anything is fetched.

    Args:
        group: the custom role's inventory group.
        source: its validated declaration.
        placements: every ``roles/web-app-cst-*`` entry that exists now.
        roles_dir: the core ``roles/`` the role is placed in.

    Raises:
        CustomRoleError: for a missing local directory, a local source the
            pull would delete, or a version that is no tag or full commit SHA.
    """
    if source.local:
        _check_local(group, source, [roles_dir / group, *placements], roles_dir)
    if source.version is None or source.commit:
        return
    refs = {
        line.split("\t", 1)[1]
        for line in _git_remote(
            None, ["ls-remote", "--", source.url], f"{group}: git ls-remote failed"
        )
        .decode(errors="replace")
        .splitlines()
        if "\t" in line
    }
    if f"refs/heads/{source.version}" in refs:
        raise CustomRoleError(
            f"{group}: {source.label('version')} '{source.version}' names a branch; pin a tag or a full commit SHA"
        )
    if f"refs/tags/{source.version}" not in refs:
        raise CustomRoleError(
            f"{group}: {source.label('version')} '{source.version}' is neither a tag nor a full commit SHA"
        )


def stage(group: str, source: Source, target: Path) -> Staged:
    """Copy the role of ``source`` into ``target`` and describe what was copied.

    Args:
        group: the custom role's inventory group.
        source: a checked declaration.
        target: a path that does not exist yet; it becomes the role directory.

    Returns:
        The source with, for a pinned version, the resolved commit, and the
        semver the repository root's manifests declare.

    Raises:
        CustomRoleError: the source cannot be read, or it holds an entry,
            such as a link to an absolute path, the pull refuses to unpack.
    """
    path = source.label("path")
    if source.version is None:
        content = Path(source.url) / source.path
        if not content.is_dir():
            raise CustomRoleError(f"{group}: {path} is not a directory in the source")
        shutil.copytree(content, target, symlinks=True, ignore=_COPY_IGNORE)
        return Staged(
            source.describe(),
            manifest_version(lambda name: local_text(Path(source.url) / name)),
            "",
            _core(source, lambda name: local_text(Path(source.url) / name)),
        )
    with tempfile.TemporaryDirectory(prefix="infinito-custom-role-") as scratch:
        _git(scratch, ["init", "--quiet", "--bare"], f"{group}: git init failed")
        _git_remote(
            scratch,
            [
                "fetch",
                "--quiet",
                "--depth",
                "1",
                "--no-tags",
                "--",
                source.url,
                source.version,
            ],
            f"{group}: git fetch of {source.version} failed",
        )
        commit = (
            _git(
                scratch,
                ["rev-parse", "--verify", "FETCH_HEAD^{commit}"],
                f"{group}: {source.version} names no commit",
            )
            .decode()
            .strip()
        )
        _check_pin(group, source, commit)
        tree = f"{commit}:{source.path}"
        kind = _git(
            scratch,
            ["cat-file", "-t", tree],
            f"{group}: {path} is not a directory in the source",
        )
        if kind.decode().strip() != "tree":
            raise CustomRoleError(f"{group}: {path} is not a directory in the source")
        archive = _git(
            scratch,
            ["archive", "--format=tar", tree],
            f"{group}: git archive of {path} failed",
        )
        version = manifest_version(lambda name: _blob_text(scratch, commit, name))
        core = _core(source, lambda name: _blob_text(scratch, commit, name))
    target.mkdir()
    try:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(target, filter="data")
    except tarfile.TarError as exc:
        raise CustomRoleError(
            f"{group}: {path} holds an entry the pull refuses to unpack: {exc}"
        ) from exc
    return Staged(source.provenance(commit), version, commit, core)


def _core(source: Source, read: Callable[[str], str | None]) -> str:
    return "" if source.replaces is None else core_release(read(PIN_FILE))


def _check_pin(group: str, source: Source, commit: str) -> None:
    if source.pinned_commit not in (None, commit):
        raise CustomRoleError(
            f"{group}: tag {source.version} resolves to commit {commit}, but "
            f"{MANIFEST_FILE} pins commit {source.pinned_commit}; the pull "
            "refuses a tag that no longer names the pinned commit"
        )


def local_text(path: Path) -> str | None:
    """Args:
        path: a file at the root of a local checkout.

    Returns:
        Its text; ``None`` for a missing file, a link or one that is no UTF-8.
    """
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return read_text(str(path))
    except UnicodeDecodeError:
        return None


def _blob_text(scratch: str, commit: str, name: str) -> str | None:
    try:
        blob = _git(scratch, ["show", f"{commit}:{name}"], f"no {name} at {commit}")
    except CustomRoleError:
        return None
    return blob.decode(errors="replace")


def _check_local(
    group: str, source: Source, placements: list[Path], roles_dir: Path
) -> None:
    if not Path(source.url).is_dir():
        raise CustomRoleError(
            f"{group}: {source.label('url')} {source.url} is not a directory"
        )
    role = (Path(source.url) / source.path).resolve()
    for placement in placements:
        resolved = placement.resolve()
        if role == resolved or role.is_relative_to(resolved):
            raise CustomRoleError(
                f"{group}: local source {role} lies in the placement directory {placement} under {roles_dir}; a pull never deletes its own source"
            )


def _git_remote(cwd: str | None, arguments: list[str], failure: str) -> bytes:
    for pause in _RETRY_PAUSES:
        try:
            return _git(cwd, arguments, failure)
        except CustomRoleError:
            time.sleep(pause)
    return _git(cwd, arguments, failure)


def _git(cwd: str | None, arguments: list[str], failure: str) -> bytes:
    env = {key: value for key, value in os.environ.items() if key not in _DROPPED_ENV}
    env.update(GIT_TERMINAL_PROMPT="0", SSH_ASKPASS_REQUIRE="never")
    result = subprocess.run(
        ["git", *arguments],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        start_new_session=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip()
        raise CustomRoleError(f"{failure}: {detail}")
    return result.stdout
