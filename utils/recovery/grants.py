"""Carry the rights of further accounts over the replay of a PostgreSQL dump.

``baudolo`` dumps without privileges and ``baudolo-restore --empty`` drops the
schemas of the login, so the rights an application gave a second account on its
own schemas and tables are in neither afterwards.
"""

from __future__ import annotations

import subprocess
from contextlib import contextmanager
from typing import TYPE_CHECKING

from baudolo.restore.run import docker_exec

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.recovery.docker import RecoveryError

if TYPE_CHECKING:
    from collections.abc import Iterator

HELD_SQL = PROJECT_ROOT / "roles/svc-db-postgres/files/sql/grants.sql"


def _psql(container: str, database: str, login: tuple[str, str], sql: bytes) -> bytes:
    user, password = login
    try:
        return docker_exec(
            container,
            ["psql", "-qtAX", "-v", "ON_ERROR_STOP=1", "-U", user, "-d", database],
            stdin=sql,
            capture=True,
            docker_env={"PGPASSWORD": password},
        ).stdout
    except subprocess.CalledProcessError as error:
        raise RecoveryError(
            f"the rights of further accounts on database '{database}' cannot be "
            f"carried over the replay: psql ended with {error.returncode}"
        ) from error


def held(container: str, database: str, login: tuple[str, str]) -> bytes:
    """
    Args:
        container: the container of the engine.
        database: the database a dump is about to be replayed into.
        login: user and password of its owner.

    Returns:
        One psql statement per right the owner gave another account on its
        schemas, tables, views and sequences; empty when there is none.
    """
    return _psql(container, database, login, read_text(str(HELD_SQL)).encode())


@contextmanager
def named_on_failure(database: str, statements: bytes) -> Iterator[None]:
    """
    Args:
        database: the database the enclosed block replays a dump into.
        statements: what :func:`held` returned.

    Raises:
        RecoveryError: the replay failed; the message carries the statements,
            because a second replay finds no right left to read.
    """
    try:
        yield
    except RecoveryError as error:
        if not statements.strip():
            raise
        raise RecoveryError(
            f"{error}\nThe replay may have dropped rights of further accounts on "
            f"database '{database}'. Once a replay went through, run in psql as "
            f"its owner:\n{statements.decode()}"
        ) from error


def give(
    container: str, database: str, login: tuple[str, str], statements: bytes
) -> None:
    """
    Args:
        container: the container of the engine.
        database: the database the dump was replayed into.
        login: user and password of its owner.
        statements: what :func:`held` returned; a right on something the dump
            does not hold is left out.
    """
    if statements.strip():
        _psql(container, database, login, statements)
