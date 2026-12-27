#!/usr/bin/env python3
"""Usage:
    move.py COMMAND --plan JSON [--control DIGEST]
    open     an empty working directory for the move, while the server runs.
    check    that directory is still an empty one, once the server is down.
    copy     a copy of the stopped cluster in that directory.
    adopt    the finished cluster of that directory becomes the new major's
             data directory, as long as the old cluster still has the control
             file DIGEST that copy reported. A record beside it keeps the
             control files of both.
    abandon  removes what this move and earlier ones did not finish.

JSON is what ``cluster.py detect`` printed for the volume.
"""

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

PG_CONTROL = Path("global") / "pg_control"
OLD = "old"
NEW = "new"
STAGE = "docker.moving"
RECORD = "moved.json"
ROOM_FACTOR = 3


class MoveError(Exception):
    pass


def allocated_bytes(paths: list[Path]) -> int:
    """Args:
        paths: Files and directories.

    Returns:
        The allocated bytes; links are not followed. A file the running
        server removes in the meantime counts nothing.
    """
    total = 0
    for path in paths:
        with contextlib.suppress(FileNotFoundError):
            total += path.lstat().st_blocks * 512
            if path.is_dir() and not path.is_symlink():
                total += allocated_bytes(list(path.iterdir()))
    return total


def outside_parts(source: Path, parts: list[Path]) -> list[str]:
    """Args:
        source: Directory of the cluster.
        parts: The files and directories directly in it.

    Returns:
        Its tablespaces and the links directly below it.
    """
    tablespaces = source / "pg_tblspc"
    links = [path for path in parts if path.is_symlink()]
    if tablespaces.is_dir():
        links += tablespaces.iterdir()
    return sorted(str(path.relative_to(source)) for path in links)


def control_digest(source: Path) -> str:
    """Args:
        source: Directory of the cluster.

    Returns:
        The SHA-256 of its control file.
    """
    return hashlib.sha256((source / PG_CONTROL).read_bytes()).hexdigest()


def cluster_parts(plan: dict) -> list[Path]:
    """Args:
        plan: What ``cluster.py detect`` printed.

    Returns:
        The paths directly below its directory.
    """
    return [
        path
        for path in Path(plan["source_path"]).iterdir()
        if path.name not in plan["foreign"]
    ]


def refuse_links(plan: dict, rels: set[str]) -> None:
    """Args:
        plan: What ``cluster.py detect`` printed.
        rels: Directories relative to the volume root.

    Raises:
        MoveError: A part of one of them is a link. The server owns the volume
            and can put one there, and root would follow it.
    """
    for rel in sorted(rels):
        path = Path(plan["root"])
        for part in Path(rel).parts:
            path /= part
            if path.is_symlink():
                raise MoveError(
                    f"{path} is a link, and a move stays inside the volume; "
                    "take the link out of the volume and deploy again"
                )


@contextlib.contextmanager
def held(path: Path, parent: int | None = None) -> Iterator[int]:
    """Args:
        path: A directory.
        parent: The descriptor of the directory it is in.

    Yields:
        Its descriptor. A server that runs meanwhile can put a link in the
        place of the directory, but not in the place of the descriptor.

    Raises:
        MoveError: It is a link.
    """
    try:
        descriptor = os.open(
            path if parent is None else path.name,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            dir_fd=parent,
        )
    except NotADirectoryError as exc:
        raise MoveError(
            f"{path} is a link or no directory, and a move stays inside the volume; "
            "take it out of the volume and deploy again"
        ) from exc
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def remove_unfinished(path: Path, major: int) -> bool:
    """Args:
        path: A working directory, or a moved cluster that never served.
        major: The descriptor of the directory it is in.

    Returns:
        Whether it was there.

    Raises:
        MoveError: It could not be removed.
    """
    names = os.listdir(major)
    try:
        if STAGE in names:
            shutil.rmtree(STAGE, dir_fd=major)
        if path.name in names and path.name != STAGE:
            os.rename(path.name, STAGE, src_dir_fd=major, dst_dir_fd=major)
            shutil.rmtree(STAGE, dir_fd=major)
    except OSError as exc:
        raise MoveError(
            f"{path.with_name(STAGE)} is left of a move and could not be removed "
            f"({exc}); no server uses it, so remove it by hand and deploy again"
        ) from exc
    return path.name in names


def abandon_move(plan: dict) -> dict:
    """Args:
        plan: What ``cluster.py detect`` printed.

    Returns:
        "abandoned" directories.

    Raises:
        MoveError: A directory is a link or could not be removed.
    """
    root = Path(plan["root"])
    moved = f"{Path(plan['target']).name}/PG_VERSION"
    abandoned = []
    with held(root) as volume:
        for rel in sorted({plan["stage"], *plan["unfinished"]}):
            path = root / rel
            if path.parent.name not in os.listdir(volume):
                continue
            with held(path.parent, volume) as major:
                if remove_unfinished(path, major):
                    abandoned.append(rel)
                if not os.access(moved, os.F_OK, dir_fd=major):
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(RECORD, dir_fd=major)
            with contextlib.suppress(OSError):
                os.rmdir(path.parent.name, dir_fd=volume)
    return {"abandoned": abandoned}


def open_move(plan: dict) -> dict:
    """Args:
        plan: What ``cluster.py detect`` printed.

    Returns:
        "stage", the absolute path of the empty working directory, with the
        "uid" and "gid" that own the cluster.

    Raises:
        MoveError: The target directory is taken, a link leads out of the
            volume, parts of the cluster lie outside its directory, or the
            file system has no room for the copy, the new cluster and its
            write-ahead log.
    """
    refuse_links(plan, {plan["source"], plan["stage"], plan["target"]})
    source = Path(plan["source_path"])
    pgdata = Path(plan["root"]) / plan["target"]
    outside = outside_parts(source, cluster_parts(plan))
    if outside:
        raise MoveError(
            f"{source} keeps {', '.join(outside)} outside its directory, "
            "which a copy would share with it; the move does not cover such a cluster"
        )
    if pgdata.is_dir() and any(pgdata.iterdir()):
        raise MoveError(
            f"{pgdata} is not empty and holds no complete cluster; "
            "move it out of the volume and deploy again"
        )
    abandon_move(plan)
    needed = ROOM_FACTOR * allocated_bytes(cluster_parts(plan))
    free = shutil.disk_usage(plan["root"]).free
    if free < needed:
        raise MoveError(
            f"the move of {source} needs {needed // 2**20} MiB of free room "
            f"on its file system, which has {free // 2**20} MiB"
        )
    stage = Path(plan["root"]) / plan["stage"]
    owner = (source / "PG_VERSION").stat()
    with held(Path(plan["root"])) as volume:
        with contextlib.suppress(FileExistsError):
            os.mkdir(stage.parent.name, dir_fd=volume)
        with held(stage.parent, volume) as major:
            os.fchown(major, owner.st_uid, owner.st_gid)
            os.mkdir(stage.name, mode=0o700, dir_fd=major)
            with held(stage, major) as empty:
                os.fchown(empty, owner.st_uid, owner.st_gid)
    return {"stage": str(stage), "uid": owner.st_uid, "gid": owner.st_gid}


def check_move(plan: dict) -> dict:
    """Args:
        plan: What ``cluster.py detect`` printed.

    Returns:
        "checked", the working directory. Without a server nothing changes
        the volume any more, so later steps may trust its names.

    Raises:
        MoveError: The server left a link in the way or something in the
            working directory.
    """
    refuse_links(plan, {plan["source"], plan["stage"]})
    stage = Path(plan["root"]) / plan["stage"]
    if any(stage.iterdir()):
        raise MoveError(
            f"{stage} is not empty although the move wrote nothing in it yet; "
            "find out what in the database writes there and deploy again"
        )
    return {"checked": str(stage)}


def copy_cluster(plan: dict) -> dict:
    """Args:
        plan: What ``cluster.py detect`` printed.

    Returns:
        "control", the fingerprint of the control file before the copy.

    Raises:
        MoveError: The server did not shut down cleanly, or cp failed. What
            cp wrote is removed at once: on a full disk no later step could
            run, and the old server would stay down.
    """
    source = Path(plan["source_path"])
    if (source / "postmaster.pid").exists():
        raise MoveError(
            f"the server on {source} still runs or was killed: its postmaster.pid is there"
        )
    control = control_digest(source)
    old = Path(plan["root"]) / plan["stage"] / OLD
    old.mkdir(mode=0o700)
    owner = (source / "PG_VERSION").stat()
    os.chown(old, owner.st_uid, owner.st_gid)
    parts = [str(path) for path in cluster_parts(plan)]
    result = subprocess.run(
        ["cp", "-a", "--reflink=auto", "--target-directory", str(old), *parts],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        shutil.rmtree(old, ignore_errors=True)
        raise MoveError(f"the copy of {source} failed: {result.stderr.strip()}")
    return {"control": control}


def sync_directory(path: Path) -> None:
    """Args:
    path: The directory.
    """
    with contextlib.suppress(OSError):
        directory = os.open(path, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def record_move(pgdata: Path, record: dict) -> None:
    """Args:
    pgdata: Directory the new cluster is about to take.
    record: The "source" directory in the volume, its "control"
        fingerprint and the one of the new cluster as "adopted". It
        replaces whatever has its name, a link included.
    """
    path = pgdata.parent / RECORD
    path.unlink(missing_ok=True)
    with path.open("x", encoding="utf-8") as file:
        json.dump(record, file)
        file.flush()
        os.fsync(file.fileno())
    sync_directory(pgdata.parent)


def adopt_move(plan: dict, control: str) -> dict:
    """Args:
        plan: What ``cluster.py detect`` printed.
        control: What copy_cluster() returned as "control".

    Returns:
        "adopted", the directory of the new cluster. The files directly in it
        reach the disk first: no server ever synced the configuration that cp
        brought, and after a power loss it could be empty.

    Raises:
        MoveError: The working directory holds no cluster of the new major, or
            a server opened the old cluster since the copy.
    """
    new = Path(plan["root"]) / plan["stage"] / NEW
    major = plan["majors"][-1]
    version = new / "PG_VERSION"
    if (
        not version.is_file()
        or version.read_text(encoding="utf-8").strip() != str(major)
        or not (new / PG_CONTROL).is_file()
    ):
        raise MoveError(f"{new} holds no PostgreSQL {major} cluster")
    if control_digest(Path(plan["source_path"])) != control:
        raise MoveError(
            f"a server opened {plan['source_path']} after it was copied, so the new "
            "cluster may lack its last changes"
        )
    for part in new.iterdir():
        if part.is_file():
            with part.open("rb") as file:
                os.fsync(file.fileno())
    sync_directory(new)
    pgdata = Path(plan["root"]) / plan["target"]
    record_move(
        pgdata,
        {"source": plan["source"], "control": control, "adopted": control_digest(new)},
    )
    new.rename(pgdata)
    sync_directory(pgdata.parent)
    return {"adopted": str(pgdata)}


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("open", "check", "copy", "adopt", "abandon"):
        sub.add_parser(name).add_argument("--plan", required=True, type=json.loads)
    sub.choices["adopt"].add_argument("--control", required=True)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Args:
        argv: Arguments without the program name.

    Returns:
        0, or 1 when the move cannot go on.
    """
    args = parse_args(argv)
    try:
        match args.command:
            case "open":
                result = open_move(args.plan)
            case "check":
                result = check_move(args.plan)
            case "copy":
                result = copy_cluster(args.plan)
            case "adopt":
                result = adopt_move(args.plan, args.control)
            case _:
                result = abandon_move(args.plan)
    except (MoveError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
