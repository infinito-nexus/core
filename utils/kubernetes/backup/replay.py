from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.kubernetes.backup.programs import statement

if TYPE_CHECKING:
    from collections.abc import Iterable

    from utils.kubernetes.backup.settings import Central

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


def _texts(engine: str, *acts: str) -> list[str]:
    return [statement(engine, f"{name}.sql") for name in acts]


def central(database: Central, digest: str, extensions: Iterable[str]) -> Calls:
    """
    Args:
        database: the database of a central engine to replace.
        digest: the checksum of its SQL.
        extensions: what its tables need.
    """
    if database.engine == "mariadb":
        return _central_mariadb(database.name, digest)
    return _central_postgres(database.name, digest, extensions)


def _central_mariadb(database: str, digest: str) -> Calls:
    """
    MariaDB cannot rename a database, so the second call moves every table in one
    statement, which happens whole or not at all.

    Args:
        database: the database of a central engine to replace.
        digest: the checksum of its SQL.
    """
    place = (database, *names(database))
    fill = _texts("mariadb", "owner", "prepare", "leftovers")
    swap = _texts("mariadb", "owner", "views", "tables", "swap", "leftovers")
    return Calls(
        fill=("replay/central/mariadb.sh", digest, *place, *fill),
        swap=("swap/central/mariadb.sh", *place, *swap),
    )


def _central_postgres(database: str, digest: str, extensions: Iterable[str]) -> Calls:
    """
    Args:
        database: the database of a central engine to replace.
        digest: the checksum of its SQL.
        extensions: what its tables need.
    """
    fresh, replaced = names(database)
    texts = _texts("postgres", "owner", "prepare", "extension", "drop")
    place = (database, fresh, replaced)
    return Calls(
        fill=("replay/central/postgres.sh", digest, *place, *texts, *extensions),
        swap=("swap/central/postgres.sh", *place, *_texts("postgres", "swap")),
    )


def postgres(service: str, digest: str) -> Calls:
    """
    Args:
        service: the service of the database an app brings itself.
        digest: the checksum of its SQL.
    """
    fresh, replaced = names(service)
    texts = _texts("postgres", "prepare", "drop")
    return Calls(
        fill=("replay/postgres.sh", digest, fresh, replaced, *texts),
        swap=("swap/postgres.sh", fresh, replaced, *_texts("postgres", "swap")),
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
