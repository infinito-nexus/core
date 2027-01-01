"""Give one account of Synapse another password hash, from inside Synapse's container."""

from __future__ import annotations

import sys
from contextlib import closing
from pathlib import Path

import psycopg2
import yaml

UPDATE = "UPDATE users SET password_hash = %s WHERE name = %s"


def realign(config: Path, name: str, password_hash: str) -> int:
    """
    Args:
        config: the homeserver.yaml whose database holds the account.
        name: the full Matrix ID of the account.
        password_hash: what Synapse's hash_password printed.

    Returns:
        How many accounts got the hash.
    """
    settings = yaml.safe_load(
        config.read_text()
    )  # nocheck: direct-yaml  the image carries no core utils
    pool = settings["database"]["args"]
    access = {key: value for key, value in pool.items() if not key.startswith("cp_")}
    with (
        closing(psycopg2.connect(**access)) as connection,
        connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(UPDATE, (password_hash, name))
        return cursor.rowcount


def main() -> None:
    config, name = sys.argv[1:]
    password_hash = sys.stdin.read().strip()
    if not password_hash:
        raise SystemExit("no hash on stdin")
    changed = realign(Path(config), name, password_hash)
    if changed != 1:
        raise SystemExit(f"{changed} accounts are named {name}")


if __name__ == "__main__":
    main()
