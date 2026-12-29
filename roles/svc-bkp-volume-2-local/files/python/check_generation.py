#!/usr/bin/env python3
"""Say YES or NO: can this backup generation bring the host back?

Run it as root on the host the backup was made on, right after the backup and
with the databases running, because it compares the generation with the live
volumes and databases.

Usage:
    check_generation.py GENERATION DATABASES_CSV [--skipped NAME ...]

Exit code 0 means YES. Exit code 1 means NO, with one line per reason.
Files are compared by size, not by content, and only those not written to
since the backup began. The PostgreSQL database ``postgres`` is not looked at.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import os
import re
import stat
import subprocess
import sys
import zlib
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

TAIL_BYTES = 512
CHUNK_BYTES = 1 << 20
CLUSTER_ROW = "*"
CLUSTER_TAIL = ".cluster"
DUMP_ENDS = (b"-- PostgreSQL database dump complete", b"-- Dump completed")
CLUSTER_ENDS = (b"-- PostgreSQL database cluster dump complete",)
ENGINE_MARKS = ("ibdata1", "PG_VERSION", "*/PG_VERSION", "*/docker/PG_VERSION")
POSTGRES_OWN = {"postgres", "template0", "template1", "template_postgis"}
MARIADB_OWN = {"mysql", "performance_schema", "sys", "lost+found"}
MARIADB_ENCODED = re.compile("@([0-9a-f]{4})")


def docker(*argv: str) -> str:
    """
    Args:
        argv: the docker subcommand with its arguments.

    Returns:
        What it printed.
    """
    return subprocess.run(
        ["docker", *argv], check=True, capture_output=True, text=True
    ).stdout


def live_volumes() -> dict[str, Path]:
    """
    Returns:
        The mountpoint of every docker volume of this host, by name.
    """
    names = docker("volume", "ls", "--quiet").split()
    if not names:
        return {}
    found = json.loads(docker("volume", "inspect", *names))
    return {volume["Name"]: Path(volume["Mountpoint"]) for volume in found}


def holds_engine(mountpoint: Path) -> bool:
    """
    Args:
        mountpoint: the mountpoint of a volume.

    Returns:
        Whether the data files of a PostgreSQL or MariaDB server lie on it.
    """
    return any(any(mountpoint.glob(mark)) for mark in ENGINE_MARKS)


def mariadb_databases(mountpoint: Path) -> set[str]:
    """
    Args:
        mountpoint: the mountpoint of a MariaDB data volume.

    Returns:
        The databases on it, without the ones MariaDB brings along.
    """
    folders = {path.name for path in mountpoint.iterdir() if path.is_dir()}
    return {
        MARIADB_ENCODED.sub(lambda code: chr(int(code[1], 16)), name)
        for name in folders - MARIADB_OWN
        if not name.startswith("#")
    }


def postgres_databases(volume: str, row: dict[str, str]) -> set[str]:
    """
    Args:
        volume: a volume that holds a PostgreSQL server.
        row: a databases.csv row of that server.

    Returns:
        The databases the server holds, without the ones it brings along.
    """
    running = docker("ps", "--filter", f"volume={volume}", "--format", "{{.Names}}")
    if not running:
        raise ValueError(f"the engine on volume {volume} is not running")
    client = ["psql", "--no-psqlrc", "--list", "--csv", "--tuples-only"]
    account = ["--username", row["username"], "--dbname", row["database"]]
    listing = docker("exec", running.split()[0], *client, *account)
    return {line[0] for line in csv.reader(io.StringIO(listing)) if line} - POSTGRES_OWN


def ending(dump: Path) -> bytes:
    """
    Args:
        dump: a sql dump, plain or gzip-compressed.

    Returns:
        Its last ``TAIL_BYTES`` bytes of sql; a gzip one is read to its end.
    """
    if dump.suffix != ".gz":
        with dump.open("rb") as handle:
            handle.seek(max(0, dump.stat().st_size - TAIL_BYTES))
            return handle.read()
    tail = b""
    with gzip.open(dump, "rb") as handle:
        while chunk := handle.read(CHUNK_BYTES):
            tail = (tail + chunk)[-TAIL_BYTES:]
    return tail


def cut_or_damaged(dump: Path, ends: tuple[bytes, ...]) -> list[str]:
    """
    Args:
        dump: a sql dump, plain or gzip-compressed.
        ends: the lines a complete dump of its kind can end with.

    Returns:
        One reason when the dump cannot be read to such a line.
    """
    try:
        tail = ending(dump)
    except (EOFError, OSError, zlib.error) as error:
        return [f"dump {dump.name} is damaged: {error}"]
    if any(end in tail for end in ends):
        return []
    return [f"dump {dump.name} is cut: its last line is missing"]


def dump_faults(
    generation: Path, rows: list[dict[str, str]], skipped: set[str]
) -> list[str]:
    """
    Args:
        generation: the generation directory.
        rows: the rows of databases.csv.
        skipped: databases the backup leaves out on purpose.

    Returns:
        One reason per row without exactly one complete dump.
    """
    faults = []
    for row in rows:
        cluster = row["database"] == CLUSTER_ROW
        stem = row["instance"] + CLUSTER_TAIL if cluster else row["database"]
        if stem in skipped:
            continue
        names = {f"{stem}.backup.sql", f"{stem}.backup.sql.gz"}
        dumps = [path for path in generation.glob("*/sql/*") if path.name in names]
        if len(dumps) != 1:
            faults.append(f"{len(dumps)} dumps of database {stem}, expected 1")
            continue
        faults += cut_or_damaged(dumps[0], CLUSTER_ENDS if cluster else DUMP_ENDS)
    return faults


def engine_faults(
    sql: Path, live: Path, rows: list[dict[str, str]], skipped: set[str]
) -> list[str]:
    """
    Args:
        sql: the dumps of one database volume in the generation.
        live: the mountpoint of that volume.
        rows: the rows of databases.csv.
        skipped: databases the backup leaves out on purpose.

    Returns:
        One reason per database of the running engine that has no dump.
    """
    volume = sql.parent.name
    dumped = {path.name.partition(".backup.sql")[0] for path in sql.iterdir()}
    known = [row for row in rows if row["database"] in dumped]
    if not known:
        whole = any(name.endswith(CLUSTER_TAIL) for name in dumped)
        return [] if whole else [f"no dump of volume {volume} is in databases.csv"]
    try:
        if (live / "ibdata1").is_file():
            present = mariadb_databases(live)
        else:
            present = postgres_databases(volume, known[0])
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        return [f"cannot list the databases on volume {volume}: {error}"]
    return [
        f"database {name} on volume {volume} has no dump"
        for name in sorted(present - dumped - skipped)
    ]


def regular_files(live: Path) -> Iterator[tuple[Path, os.stat_result]]:
    """
    Args:
        live: the mountpoint of a volume.

    Yields:
        The path of every regular file on it, relative to it, with its state.
    """
    for folder, _folders, names in os.walk(live):
        for name in names:
            path = Path(folder, name)
            try:
                state = path.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(state.st_mode):
                yield path.relative_to(live), state


def file_faults(copy: Path, live: Path, started: float) -> tuple[list[str], int]:
    """
    Args:
        copy: the files of one volume in the generation.
        live: the mountpoint of that volume.
        started: when the backup began, in seconds since the epoch.

    Returns:
        One reason when files are missing in the copy or have another size
        there, or when the copy holds no file at all although the volume does.
        Beside it the number of files written to since, which nobody compared.
    """
    compared, changed, damaged = 0, 0, []
    for path, state in regular_files(live):
        if state.st_mtime >= started:
            changed += 1
            continue
        compared += 1
        saved = copy / path
        if saved.is_symlink() or not saved.is_file():
            damaged.append(f"{str(path)!r} (missing)")
        elif (size := saved.stat().st_size) != state.st_size:
            damaged.append(f"{str(path)!r} ({size} of {state.st_size} bytes)")
    volume = copy.parent.name
    if damaged:
        amount = f"{len(damaged)} of {compared} files are damaged"
        return [f"volume {volume}: {amount}, the first is {damaged[0]}"], changed
    if changed and not any(names for _folder, _folders, names in os.walk(copy)):
        return [f"volume {volume}: the copy is empty, the volume holds files"], changed
    return [], changed


def faults_of(
    generation: Path, databases_csv: Path, skipped: set[str]
) -> tuple[list[str], int]:
    """
    Args:
        generation: ``<backups>/<machine-hash>/backup-docker-to-local/<time>``.
        databases_csv: the list of databases the backup dumps.
        skipped: volumes and databases the backup leaves out on purpose.

    Returns:
        Every reason why the generation does not bring the host back, and the
        number of files nobody compared because they were written to since.
    """
    manifest = generation / "manifest.json"
    if not manifest.is_file():
        return [f"{manifest} is missing: the backup did not run to its end"], 0
    held = json.loads(manifest.read_text(encoding="utf-8"))["volumes"]
    with databases_csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter=";"))
    live = live_volumes()
    started = (
        datetime.strptime(generation.name, "%Y%m%d%H%M%S").astimezone().timestamp()
    )
    faults = [
        f"volume {name} of this host is not in the backup"
        for name in sorted(live.keys() - held.keys() - skipped)
    ]
    faults += dump_faults(generation, rows, skipped)
    uncompared = 0
    for name in sorted(held.keys() - skipped):
        copy = generation / name
        if name not in live:
            faults.append(f"volume {name} is not on this host, nothing to compare")
        elif held[name]["dumped"]:
            faults += engine_faults(copy / "sql", live[name], rows, skipped)
        elif held[name]["database"] or holds_engine(live[name]):
            faults.append(f"volume {name} holds a database without a dump")
        else:
            found, changed = file_faults(copy / "files", live[name], started)
            faults += found
            uncompared += changed
    return faults, uncompared


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("generation", type=Path)
    parser.add_argument("databases_csv", type=Path)
    parser.add_argument("--skipped", nargs="*", default=[], metavar="NAME")
    args = parser.parse_args(argv)
    faults, uncompared = faults_of(
        args.generation.resolve(), args.databases_csv, {*args.skipped}
    )
    for fault in faults:
        print(f"NO: {fault}")
    if not faults:
        print(f"YES: {args.generation} is complete")
        print(f"{uncompared} files were written to since and not compared")
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main())
