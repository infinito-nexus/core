#!/usr/bin/env python3
"""Print what the former bridge sidecar of web-app-atmo knew, as the memory of the sync that follows it.

Usage: bridge_memory.py VOLUME STATEMENT

Args:
    VOLUME: name of the volume that holds its ``state.sqlite``.
    STATEMENT: the SQL statement that selects the memory as one JSON text.

Prints ``null`` when this host has no such state. Ends with an error while a container still uses the volume.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

DATABASE = "state.sqlite"


def _container(*arguments: str) -> str:
    return subprocess.run(
        ["container", *arguments], check=True, capture_output=True, text=True
    ).stdout.strip()


def main(volume: str, statement: str) -> int:
    if volume not in _container("volume", "ls", "--quiet").splitlines():
        print("null")
        return 0
    users = _container("ps", "--quiet", "--filter", f"volume={volume}").split()
    if users:
        print(f"{volume} is still in use by {', '.join(users)}", file=sys.stderr)
        return 1
    root = _container("volume", "inspect", "--format", "{{.Mountpoint}}", volume)
    database = Path(root) / DATABASE
    if not database.is_file():
        print("null")
        return 0
    with closing(sqlite3.connect(f"file:{database}?mode=rw", uri=True)) as connection:
        print(connection.execute(statement).fetchone()[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
