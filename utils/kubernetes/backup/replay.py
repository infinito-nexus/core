from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.kubernetes.backup.programs import statement

if TYPE_CHECKING:
    from collections.abc import Iterable

FRESH, REPLACED = "infinito_restore", "infinito_replaced"
LEFT_BY_A_RESTORE = re.compile(rf"(?:{FRESH}|{REPLACED})_[0-9a-f]{{12}}_[0-9a-f]{{8}}")


@dataclass(frozen=True)
class Calls:
    """The two steps that replace a database inside a pod.

    Attributes:
        fill: the file of the program that takes the SQL, and its arguments.
        swap: the file of the one that puts the new database into the place of
            the old one, and its arguments. Nobody sends it before the first one
            reported success.
    """

    fill: tuple[str, ...]
    swap: tuple[str, ...]


def names(database: str) -> tuple[str, str]:
    """
    Args:
        database: the database to replace.

    Returns:
        The name of the new one until it is complete, and the name of the old one
        until it is gone. Both belong to this one restore of this one database.
    """
    own = hashlib.sha256(database.encode()).hexdigest()[:12]
    once = secrets.token_hex(4)
    return f"{FRESH}_{own}_{once}", f"{REPLACED}_{own}_{once}"


def central_postgres(database: str, digest: str, extensions: Iterable[str]) -> Calls:
    """
    Args:
        database: the database of a central engine to replace.
        digest: the checksum of its SQL.
        extensions: what its tables need.
    """
    fresh, replaced = names(database)
    acts = ("owner", "prepare", "extension", "drop")
    texts = (statement(f"{name}.sql") for name in acts)
    place = (database, fresh, replaced)
    return Calls(
        fill=("replay/central_postgres.sh", digest, *place, *texts, *extensions),
        swap=("swap/central_postgres.sh", *place, statement("swap.sql")),
    )


def postgres(service: str, digest: str) -> Calls:
    """
    Args:
        service: the service of the database an app brings itself.
        digest: the checksum of its SQL.
    """
    fresh, replaced = names(service)
    texts = (statement(f"{name}.sql") for name in ("prepare", "drop"))
    return Calls(
        fill=("replay/postgres.sh", digest, fresh, replaced, *texts),
        swap=("swap/postgres.sh", fresh, replaced, statement("swap.sql")),
    )


def mariadb(service: str, digest: str, folder: str) -> Calls:
    """
    Args:
        service: the service of the database an app brings itself.
        digest: the checksum of its SQL.
        folder: where its pod mounts its files. MariaDB cannot rename a database,
            so the SQL waits there, in a file the server does not look at.
    """
    fresh, _ = names(service)
    file = f"{folder}/{fresh}.sql"
    return Calls(
        fill=("replay/mariadb.sh", digest, file), swap=("swap/mariadb.sh", file)
    )
