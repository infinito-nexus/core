#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import sqlite3
import sys
from pathlib import Path

folder = Path(os.environ["STORE"])
store = sqlite3.connect(folder / "rows")
store.create_function("pg_sleep", 1, lambda _seconds: "")
store.create_function("SLEEP", 1, lambda _seconds: "")
store.execute(
    "CREATE TABLE IF NOT EXISTS failover_check (run, seq, PRIMARY KEY (run, seq))"
)
given = dict(re.findall(r"\b(run|wait_seconds) ?= ?'?(\w+)", " ".join(sys.argv[2:])))
for line in sys.stdin:
    statement = re.sub(r"(:'run'|@run\b)", f"'{given['run']}'", line)
    statement = re.sub(r"[:@]wait_seconds\b", given["wait_seconds"], statement)
    for row in store.execute(statement.strip()):
        print(row[0], flush=True)
    store.commit()
    if store.total_changes and not (folder / "lost").exists():
        (folder / "lost").touch()
        sys.exit(2)
