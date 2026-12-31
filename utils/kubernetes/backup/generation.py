from __future__ import annotations

import fcntl
import filecmp
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.errors import BackupError, BusyError
from utils.kubernetes.backup.folders import (
    PRIVATE,
    is_own,
    open_listed,
    open_own,
    open_safe,
    open_shared,
    private_folder,
    way_to,
)
from utils.recovery import manifest
from utils.recovery.layout import (
    CLUSTER_SUFFIX,
    DUMP_SUFFIX,
    FILES_DIR,
    MANIFEST_FILE,
    MANIFEST_SCHEMA,
    SQL_DIR,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from utils.kubernetes.backup.settings import Settings

MACHINE_ID = Path("/etc/machine-id")
UNFINISHED = "."
LOST = "the cluster lost this volume, and an older backup holds it"


def written(generation: Path) -> dict[str, Any]:
    """
    Args:
        generation: the folder of a generation.

    Returns:
        Its manifest, nothing when it cannot be read any more.
    """
    try:
        return manifest.read(generation) or {}
    except ValueError:
        return {}


def place_of(root: Path, name: str, machine_id: Path) -> Path:
    """
    Args:
        root: the folder of all backups.
        name: the folder of this kind of backup.
        machine_id: the file that tells this host from others.

    Returns:
        Where this host keeps them.
    """
    with machine_id.open("rb") as own:
        return root / hashlib.file_digest(own, "sha256").hexdigest() / name


class Repository:
    """
    Args:
        root: the folder of all backups. Its group may list the generations.
        name: the folder of this kind of backup.
        reserve_percent: the part of the disk that stays free.
        machine_id: the file that tells this host from others.

    Attributes:
        path: where it lies, for a message.
        folder: the way to work with it. The owner of ``root`` may rename what
            lies at ``path``, and nothing in it.
    """

    def __init__(
        self,
        root: Path,
        name: str,
        reserve_percent: int,
        machine_id: Path,
    ) -> None:
        if not root.is_dir():
            raise BackupError(f"{root} is missing")
        self.reserve_percent = reserve_percent
        self.path = place_of(root, name, machine_id)
        above = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        owner = os.fstat(above)
        self.above = open_shared(self.path.parent.name, above, owner)
        self.handle = open_listed(name, self.above, owner.st_gid)
        os.close(above)
        self.folder = way_to(self.handle)

    def generations(self) -> list[Path]:
        """
        Returns:
            The finished ones this account made, the newest first.
        """
        return sorted(
            (
                path
                for path in self.folder.iterdir()
                if is_own(path.lstat()) and not path.name.startswith(UNFINISHED)
            ),
            reverse=True,
        )

    def files_before(self, role: str, claim: str) -> Path | None:
        """
        Args:
            role: the role id.
            claim: one of its claims.

        Returns:
            The files of the newest generation that holds the claim.
        """
        inner = Path(role, claim, FILES_DIR)
        for path in self.generations():
            if (path / inner).is_dir():
                return way_to(open_own(path.name, self.handle)) / inner
        return None

    def spare(self) -> int:
        """
        Returns:
            How many bytes a backup may still write before it touches the
            reserve. None are left once the disk runs out of inodes.
        """
        disk = os.statvfs(self.folder)
        kept = disk.f_blocks * self.reserve_percent // 100
        if disk.f_favail < disk.f_files * self.reserve_percent // 100:
            return 0
        return (disk.f_bavail - kept) * disk.f_frsize

    def check_room(self, wanted: int) -> None:
        """
        Args:
            wanted: the bytes about to be written.

        Raises:
            BackupError: they do not fit beside the reserve.
        """
        spare = max(self.spare(), 0)
        if spare <= wanted:
            raise BackupError(
                f"{self.path} has room for {spare} bytes, {wanted} are needed, and "
                f"{self.reserve_percent} percent of the disk stay free"
            )

    def tidy(self) -> None:
        """
        Removes what a killed run left. A finished generation only gets its name
        back, whoever took it.
        """
        for path in self.folder.iterdir():
            if not path.name.startswith(UNFINISHED) or not is_own(path.lstat()):
                continue
            finished = path.with_name(path.name.removeprefix(UNFINISHED))
            if not written(path):
                shutil.rmtree(path)
            elif not finished.exists():
                path.rename(finished)

    @contextmanager
    def locked(self) -> Iterator[None]:
        """
        Yields:
            Once nobody else is at work. A repository without a generation is
            gone afterwards.

        Raises:
            BusyError: another run is at work.
        """
        handle = os.open(self.folder, os.O_RDONLY)
        try:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise BusyError(
                    f"another backup or a restore works with {self.path}"
                ) from exc
            self.tidy()
            try:
                yield
            finally:
                if not any(self.folder.iterdir()):
                    os.rmdir(self.path.name, dir_fd=self.above)
        finally:
            os.close(handle)


def repository_of(settings: Settings) -> Repository:
    return Repository(
        Path(settings.backups),
        settings.repository,
        settings.reserve_percent,
        MACHINE_ID,
    )


def open_generation(settings: Settings, generation: Path) -> int:
    """
    Args:
        settings: what the deploy gave.
        generation: the folder the administrator named.

    Returns:
        The folder, open.

    Raises:
        BackupError: another account could have filled it or could put another
            one in its place, or a link stands on the way to it.
    """
    path = generation.absolute()
    plain = Path(os.path.normpath(path))
    root = Path(settings.backups)
    places = [
        place_of(top, settings.repository, MACHINE_ID) for top in (root, root.resolve())
    ]
    if plain.parent in places and plain.resolve() == path.resolve():
        return open_own(plain.name, repository_of(settings).handle, plain)
    return open_own(path.name, open_safe(path.parent), path)


class Generation:
    """
    Args:
        repository: where it is written.
        name: the time it starts in UTC, ``YYYYmmddHHMMSS``.
    """

    def __init__(self, repository: Repository, name: str) -> None:
        self.repository = repository
        self.name = name
        self.unfinished = f"{UNFINISHED}{name}"
        self.volumes: dict[str, dict[str, Any]] = {}
        self.left_out: dict[str, str] = {}
        self.failed: dict[str, str] = {}
        self.late: dict[str, str] = {}
        if (repository.folder / name).exists():
            raise BackupError(f"the generation {name} exists already")
        os.mkdir(self.unfinished, PRIVATE, dir_fd=repository.handle)
        self.folder = way_to(open_own(self.unfinished, repository.handle))

    @contextmanager
    def part(self, role: str, claim: str, kind: str) -> Iterator[Path]:
        """
        Args:
            role: the role id.
            claim: one of its claims.
            kind: ``files`` or ``sql``.

        Yields:
            An empty folder. The claim is gone from the generation when the
            block fails.

        Raises:
            BackupError: the generation holds the claim already.
        """
        outer = private_folder(self.folder / role) / claim
        try:
            outer.mkdir(PRIVATE)
        except FileExistsError as exc:
            raise BackupError(f"{role}/{claim} is saved already") from exc
        try:
            yield private_folder(outer / kind)
        except BaseException:
            shutil.rmtree(outer)
            raise

    def is_empty(self) -> bool:
        """
        Returns:
            Whether it holds neither a file nor a dump.
        """
        return not any(
            entry.get("dumped") or entry.get("files") for entry in self.volumes.values()
        )

    def finish(self) -> Path:
        """
        Returns:
            The finished generation, which is on the disk and visible.

        Raises:
            BackupError: it holds nothing.
        """
        if self.is_empty():
            reasons = [*self.failed.values()] if self.failed else ["no app holds data"]
            raise BackupError(f"nothing was saved: {'; '.join(reasons)}")
        document = {
            "schema": MANIFEST_SCHEMA,
            "layout": {
                "files_dir": FILES_DIR,
                "sql_dir": SQL_DIR,
                "dump_suffix": DUMP_SUFFIX,
                "cluster_suffix": CLUSTER_SUFFIX,
            },
            "volumes": self.volumes,
            "left_out": self.left_out,
            "failed": self.failed,
            "late": self.late,
        }
        os.sync()
        text = json.dumps(document, indent=2, sort_keys=True)
        (self.folder / MANIFEST_FILE).write_text(text + "\n", encoding="utf-8")
        os.sync()
        outer = self.repository.handle
        os.rename(self.unfinished, self.name, src_dir_fd=outer, dst_dir_fd=outer)
        return self.repository.path / self.name

    def discard(self) -> None:
        shutil.rmtree(self.repository.folder / self.unfinished)


@contextmanager
def unpacking(target: Path) -> Iterator[Callable[[bytes], Any]]:
    """
    Args:
        target: an empty folder.

    Yields:
        Takes a tar stream, piece by piece. The files keep their owner by its
        number, their rights and their times.

    Raises:
        BackupError: the stream is no archive, or the disk refuses it.
    """
    command = [
        "tar",
        "--extract",
        "--file=-",
        f"--directory={target}",
        "--numeric-owner",
        "--same-owner",
        "--same-permissions",
        "--delay-directory-restore",
    ]
    with (
        tempfile.TemporaryFile() as said,
        subprocess.Popen(command, stdin=subprocess.PIPE, stderr=said) as unpack,
    ):
        is_broken = False
        try:
            yield unpack.stdin.write
        except BrokenPipeError:
            is_broken = True
        except BaseException:
            unpack.kill()
            raise
        finally:
            with suppress(BrokenPipeError):
                unpack.stdin.close()
        if unpack.wait() or is_broken:
            said.seek(0)
            words = said.read().decode(errors="replace").strip()
            raise BackupError(f"tar did not unpack the files: {words}")


def _refuse(problem: OSError) -> None:
    raise BackupError(f"a saved folder cannot be read: {problem}") from problem


def content_of(source: Path) -> Iterator[Path]:
    """
    Args:
        source: a folder.

    Yields:
        Everything in it, a folder after its content. Whoever unpacks in this
        order may fill a folder before it becomes read-only.
    """
    for name_of_folder, inner, files in os.walk(source, topdown=False, onerror=_refuse):
        folder = Path(name_of_folder)
        links = [name for name in inner if (folder / name).is_symlink()]
        yield from (folder / name for name in sorted([*files, *links]))
        if folder != source:
            yield folder


def measured(folder: Path) -> dict[str, int]:
    """
    Args:
        folder: the files of a volume.

    Returns:
        ``files``, how many it holds beside folders, and ``bytes``, their size.
    """
    count = {"files": 0, "bytes": 0}
    for path in content_of(folder):
        state = path.lstat()
        if not stat.S_ISDIR(state.st_mode):
            count["files"] += 1
            count["bytes"] += state.st_size
    return count


def _is_same(fresh: Path, before: Path) -> bool:
    try:
        new, old = fresh.lstat(), before.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return (
        stat.S_ISREG(new.st_mode)
        and new.st_nlink == 1
        and (new.st_mode, new.st_uid, new.st_gid, new.st_size, int(new.st_mtime))
        == (old.st_mode, old.st_uid, old.st_gid, old.st_size, int(old.st_mtime))
        and filecmp.cmp(fresh, before, shallow=False)
    )


def is_folder(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def settle(fresh: Path, before: Path | None) -> dict[str, int]:
    """
    Args:
        fresh: the files that were just saved.
        before: the same volume in an older generation, which stays as it is.

    Returns:
        What ``measured`` says about them, and ``linked``, how many are shared
        with the older generation.
    """
    linked = 0
    twins = {fresh} if before else set()
    aside = fresh.with_name(".link")
    for name_of_folder, _, names in os.walk(fresh):
        folder = Path(name_of_folder)
        times = folder.stat()
        twin = before / folder.relative_to(fresh) if before else None
        is_twin = folder in twins or (folder.parent in twins and is_folder(twin))
        if is_twin:
            twins.add(folder)
        for name in names:
            path = folder / name
            if is_twin and _is_same(path, twin / name):
                aside.hardlink_to(twin / name)
                aside.replace(path)
                linked += 1
        os.utime(folder, ns=(times.st_atime_ns, times.st_mtime_ns))
    return {**measured(fresh), "linked": linked}
