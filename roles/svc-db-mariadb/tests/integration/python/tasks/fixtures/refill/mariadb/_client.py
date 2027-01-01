#!/usr/bin/env python3
"""The ``mariadb`` client and the server behind it, reduced to replication state.

Environment:
    STUB_INSTANCES: directory of all instances, one per host id.
    STUB_DATADIR: data directory of the instance a client without ``-h`` and
        without a socket runs in.
    STUB_LOG: the calls of that instance.
"""

import fcntl
import json
import os
import re
import sys
from pathlib import Path


def target(argv: list[str]) -> Path:
    """The directory of the instance the client connects to."""
    for number, word in enumerate(argv):
        if word == "-h":
            return Path(os.environ["STUB_INSTANCES"], argv[number + 1].split(".")[-1])
        if word.startswith("--socket"):
            socket = word.partition("=")[2] or argv[number + 1]
            return Path(socket).parent
    return Path(os.environ["STUB_DATADIR"]).parent


def replication(state: dict, root: Path) -> str:
    if not state["master"]:
        return ""
    source = root.parent / state["master"].split(".")[-1] / "server-up"
    running = "Yes" if source.exists() else "Connecting"
    return f"Slave_IO_Running: {running}\nSlave_SQL_Running: Yes"


def read(state: dict, root: Path, query: str) -> str:
    if "SHOW SLAVE STATUS" in query:
        return replication(state, root)
    if query.startswith("SELECT") and "gtid_current_pos" in query:
        rows = (root / "datadir/mysql/rows").read_text()  # nocheck: cache-read tempdir
        return f"0-1-{len(rows.splitlines())}"
    if query == "SELECT @@GLOBAL.read_only":
        return str(state["read_only"])
    if "MASTER_GTID_WAIT" in query or "rpl_semi_sync_master_enabled" in query:
        return "0"
    return ""


def write(state: dict, query: str) -> None:
    if switched := re.search(r"SET GLOBAL read_only = (\d)", query):
        state["read_only"] = int(switched[1])
    elif source := re.search(r"MASTER_HOST='([^']+)'", query):
        state["master"] = source[1]
    elif query == "RESET SLAVE ALL":
        state["master"] = ""


def main(argv: list[str]) -> int:
    root = target(argv)
    if not (root / "server-up").exists():
        sys.stderr.write("ERROR 2002: cannot connect\n")
        return 1
    query = argv[argv.index("-e") + 1] if "-e" in argv else sys.stdin.read()
    if "CREATE USER" in query:
        server = (root / "server-up").read_text()  # nocheck: cache-read tempdir
        with Path(os.environ["STUB_LOG"]).open("a") as log:
            log.write(f"created the users on the {server}")
    with (root / "server.json").open("r+") as store:
        fcntl.flock(store, fcntl.LOCK_EX)
        state = json.load(store)
        reply = read(state, root, query.strip())
        write(state, query.strip())
        store.seek(0)
        store.truncate()
        json.dump(state, store)
    if reply:
        print(reply)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
