#!/usr/bin/env python3
"""Stand-in for the ``container`` command on a host that already runs GitLab.

Env:
    STUB_ROOT: directory with the files "container" and "service", the images the web
        container and the swarm service were created from, empty without one, and
        "gitlab.db", the SQLite file that answers in place of the GitLab database.
"""

import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(os.environ["STUB_ROOT"])
MISSING_TABLE = "no such table: "


def inspect(kind: str, name: str) -> None:
    image = (ROOT / kind).read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    if not image:
        sys.exit(f"Error response from daemon: No such {kind}: {name}")
    print(image)


def psql(statement: str) -> None:
    with sqlite3.connect(ROOT / "gitlab.db") as database:
        try:
            rows = database.execute(statement).fetchall()
        except sqlite3.OperationalError as error:
            table = str(error).removeprefix(MISSING_TABLE)
            print(f'ERROR:  relation "{table}" does not exist', file=sys.stderr)
            sys.exit(3)
    for row in rows:
        print("|".join(str(value) for value in row))


if "inspect" in sys.argv:
    inspect("service" if sys.argv[1] == "service" else "container", sys.argv[-1])
else:
    psql(sys.stdin.read())
