from __future__ import annotations

import gzip
import hashlib
import os
import re
import stat
import subprocess
import tempfile
import zlib
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.cluster import CHUNK, Cluster, Pod
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.backup.generation import (
    content_of,
    measured,
    settle,
    unpacking,
)
from utils.kubernetes.backup.helper import FOLDER, Volume, helper
from utils.kubernetes.backup.workloads import name_of
from utils.recovery.layout import DUMP_SUFFIX, FILES_DIR, SQL_DIR

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping
    from pathlib import Path

    from utils.kubernetes.backup.generation import Generation
    from utils.kubernetes.backup.settings import Database, Settings

SHELL = "bash"
CLOSING = {
    "postgres": b"-- PostgreSQL database dump complete",
    "mariadb": b"-- Dump completed",
}
_TAIL = 512
_SIZE = re.compile(rb"(\d+)\s")
_SUM = re.compile(r"^([0-9a-f]{64})  -$", re.MULTILINE)


def _compare(said: str, digest: str, claim: str) -> None:
    """
    Args:
        said: what the pod printed, the checksum of its end in a line of its own.
        digest: the checksum of this end.
        claim: the volume named in an error.
    """
    theirs = _SUM.findall(said)
    if theirs != [digest]:
        raise BackupError(f"{claim} did not arrive complete")


def _measured(cluster: Cluster, pod: Pod, claim: str) -> int:
    """
    Args:
        cluster: the cluster.
        pod: the pod that mounts the volume.
        claim: the volume named in an error.

    Returns:
        How many bytes the volume holds.
    """
    said: list[bytes] = []
    cluster.pull(pod, "measure_files.sh", FOLDER, sink=said.append)
    found = _SIZE.match(b"".join(said))
    if not found:
        raise BackupError(f"{claim} did not tell its size")
    return int(found[1]) * 1024


def save_files(
    cluster: Cluster, generation: Generation, volume: Volume, settings: Settings
) -> dict[str, Any]:
    """
    Args:
        cluster: the cluster.
        generation: the backup that is written.
        volume: the volume to copy.
        settings: the image and the times.

    Returns:
        What the manifest says about the volume.

    Raises:
        BackupError: the copy is not complete, or does not fit beside the
            reserve.
    """
    repository, claim = generation.repository, volume.claim
    digest = hashlib.sha256()
    with (
        generation.part(volume.role, claim, FILES_DIR) as target,
        helper(cluster, volume, settings, is_writing=False) as pod,
    ):
        repository.check_room(_measured(cluster, pod, claim))
        with unpacking(target) as unpack:

            def keep(chunk: bytes) -> None:
                repository.check_room(len(chunk))
                digest.update(chunk)
                unpack(chunk)

            said = cluster.pull(pod, "send_files.sh", FOLDER, sink=keep)
        _compare(said, digest.hexdigest(), claim)
        return settle(target, repository.files_before(volume.role, claim))


def _database_pod(cluster: Cluster, role: str, database: Database) -> Pod:
    workloads = cluster.listed(role, "deployments")
    for workload in workloads:
        if name_of(workload) == database.service:
            for pod in cluster.pods_of(role, workload):
                if pod["status"].get("phase") == "Running":
                    container = workload["spec"]["template"]["spec"]["containers"][0]
                    return Pod(role, name_of(pod), container["name"], SHELL)
    raise BackupError(f"the database {database.service} does not run")


def dump_path(folder: Path, role: str, database: Database) -> Path:
    """
    Args:
        folder: a generation.
        role: the role id.
        database: one of its databases.

    Returns:
        The file of its dump.
    """
    name = f"{database.service}{DUMP_SUFFIX}"
    return folder / role / database.claim / SQL_DIR / name


def save_database(
    cluster: Cluster, generation: Generation, role: str, database: Database
) -> dict[str, Any]:
    """
    Args:
        cluster: the cluster.
        generation: the backup that is written.
        role: the role id.
        database: the database to dump.

    Returns:
        What the manifest says about its volume.

    Raises:
        BackupError: the dump is not complete, or does not fit beside the
            reserve.
    """
    repository = generation.repository
    pod = _database_pod(cluster, role, database)
    size, tail = 0, b""
    with generation.part(role, database.claim, SQL_DIR):
        target = dump_path(generation.folder, role, database)
        with gzip.open(target, "wb", compresslevel=6) as dump:

            def keep(chunk: bytes) -> None:
                nonlocal size, tail
                repository.check_room(len(chunk))
                size += len(chunk)
                tail = (tail + chunk)[-_TAIL:]
                dump.write(chunk)

            cluster.pull(pod, f"dump/{database.engine}.sh", sink=keep)
        if CLOSING[database.engine] not in tail:
            raise BackupError(f"the dump of {database.service} has no end")
    return {
        "database": True,
        "dumped": True,
        "engine": database.engine,
        "bytes": size,
    }


def _name(path: Path, source: Path) -> bytes:
    return os.fsencode(f"./{path.relative_to(source)}\0")


def _rights(source: Path) -> Iterator[tuple[int, list[bytes]]]:
    """
    Args:
        source: a folder.

    Yields:
        Each kind of rights in it, with the names of the files or folders that
        have them. Files come before folders, and a folder its owner may not
        enter comes alone and after its content.
    """
    files: dict[int, list[bytes]] = {}
    folders: dict[int, list[bytes]] = {}
    closed: list[tuple[int, list[bytes]]] = []
    for path in content_of(source):
        state = path.lstat().st_mode
        rights, name = stat.S_IMODE(state), _name(path, source)
        if stat.S_ISLNK(state):
            continue
        if not stat.S_ISDIR(state):
            files.setdefault(rights, []).append(name)
        elif rights & stat.S_IXUSR:
            folders.setdefault(rights, []).append(name)
        else:
            closed.append((rights, [name]))
    yield from (*files.items(), *folders.items(), *closed)


def _packed(source: Path) -> Iterator[bytes]:
    with tempfile.TemporaryFile() as said, tempfile.NamedTemporaryFile() as wanted:
        wanted.writelines(_name(path, source) for path in content_of(source))
        wanted.flush()
        command = [
            "tar",
            "--create",
            "--file=-",
            "--format=gnu",
            "--numeric-owner",
            "--no-recursion",
            f"--directory={source}",
            "--null",
            f"--files-from={wanted.name}",
        ]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=said) as pack:
            while chunk := pack.stdout.read(CHUNK):
                yield chunk
        if pack.returncode:
            said.seek(0)
            words = said.read().decode(errors="replace").strip()
            raise BackupError(f"tar did not read {source}: {words}")


def check_files(source: Path, saved: Mapping[str, Any]) -> None:
    """
    Args:
        source: the saved files of a volume.
        saved: what the manifest says about them.

    Raises:
        BackupError: they are not all there any more.
    """
    found = measured(source)
    wanted = {key: saved[key] for key in found}
    if found != wanted:
        raise BackupError(f"{source} holds {found}, and {wanted} were saved")


def restore_files(
    cluster: Cluster, source: Path, volume: Volume, settings: Settings
) -> None:
    """
    Args:
        cluster: the cluster.
        source: the saved files that replace the content of the volume.
        volume: the volume to fill. Its Deployments stand still.
        settings: the image and the times.

    Raises:
        BackupError: the volume did not get every file.
    """
    with helper(cluster, volume, settings, is_writing=True) as pod:

        def give(name: str, *arguments: str, chunks: Iterable[bytes]) -> None:
            digest = hashlib.sha256()

            def counted() -> Iterator[bytes]:
                for chunk in chunks:
                    digest.update(chunk)
                    yield chunk

            said = cluster.push(pod, name, FOLDER, *arguments, source=counted())
            _compare(said, digest.hexdigest(), volume.claim)

        give("receive_files.sh", chunks=_packed(source))
        for rights, names in _rights(source):
            give("set_rights.sh", f"{rights:04o}", chunks=names)


def _read_dump(path: Path) -> Iterator[bytes]:
    try:
        with gzip.open(path, "rb") as dump:
            while chunk := dump.read(CHUNK):
                yield chunk
    except (EOFError, OSError, zlib.error) as exc:
        raise BackupError(f"{path} is damaged: {exc}") from exc


def check_dump(path: Path, engine: str, saved: Mapping[str, Any]) -> str:
    """
    Args:
        path: a dump.
        engine: the engine it was made by.
        saved: what the manifest says about it.

    Returns:
        The checksum of its SQL.

    Raises:
        BackupError: the dump is damaged, or not all of it is there.
    """
    digest, size, tail = hashlib.sha256(), 0, b""
    for chunk in _read_dump(path):
        digest.update(chunk)
        size += len(chunk)
        tail = (tail + chunk)[-_TAIL:]
    if CLOSING[engine] not in tail:
        raise BackupError(f"{path} has no end")
    if size != saved["bytes"]:
        raise BackupError(f"{path} holds {size} bytes, and {saved['bytes']} were saved")
    return digest.hexdigest()


def restore_database(
    cluster: Cluster, path: Path, digest: str, role: str, database: Database
) -> None:
    """
    Args:
        cluster: the cluster.
        path: the dump.
        digest: the checksum of its SQL.
        role: the role id.
        database: the database to replace.

    Raises:
        BackupError: the database refused the dump, or did not get all of it.
    """
    pod = _database_pod(cluster, role, database)
    replay = f"replay/{database.engine}.sh"
    cluster.push(pod, replay, digest, source=_read_dump(path))
