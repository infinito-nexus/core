"""The part of psycopg2 the entrypoint uses, over the files of STUB_DIR.

Args:
    installed: the database holds the tables of Odoo when this file exists.
    connection: receives the arguments of ``connect`` as JSON.
    calls: receives ``lock``, ``look`` (for the tables of Odoo) and ``unlock``
        beside the calls of the programs.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

STATE = Path(os.environ["STUB_DIR"])


def note(call: str) -> None:
    with (STATE / "calls").open("a", encoding="utf-8") as log:
        log.write(f"{call}\n")


class Connection:
    autocommit = False
    held = False

    def hold(self, held: bool) -> None:
        if held == self.held:
            return
        self.held = held
        note("lock" if held else "unlock")

    def cursor(self) -> Cursor:
        return Cursor(self)

    def close(self) -> None:
        self.hold(False)


class Cursor:
    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    def execute(self, statement: str) -> None:
        if "pg_advisory_lock(" in statement:
            self.connection.hold(True)
        if "ir_module_module" in statement:
            note("look")
        if "pg_advisory_unlock(" in statement:
            self.connection.hold(False)

    def fetchone(self) -> tuple[str | None]:
        return ("ir_module_module" if (STATE / "installed").exists() else None,)


def connect(**arguments: str) -> Connection:
    (STATE / "connection").write_text(json.dumps(arguments), encoding="utf-8")
    return Connection()
