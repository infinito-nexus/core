from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.cluster import OBJECT_NAME, SHELL, Pod
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.backup.programs import statement
from utils.kubernetes.backup.replay import LEFT_BY_A_RESTORE
from utils.kubernetes.backup.workloads import name_of
from utils.kubernetes.status import (
    ENGINE_LABEL,
    INSTANCE,
    INSTANCE_LABEL,
    SIGN_IN_SUFFIX,
    reached,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from utils.kubernetes.backup.cluster import Cluster
    from utils.kubernetes.backup.settings import Central

ENGINE = "postgres"
WRITER = {INSTANCE_LABEL: INSTANCE, "cnpg.io/instanceRole": "primary"}
MAINTENANCE = "postgres"
SQL_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}")
REACHED_SCHEMAS = ("public", "pg_catalog")


def kept_by_nobody(role: str, name: str) -> str:
    """
    Args:
        role: the role id of the engine.
        name: the name of one of its databases.

    Returns:
        Why no backup needs it, empty for every other one.
    """
    if name == MAINTENANCE:
        return "the operator signs in here, and no app does"
    if name == f"{role}{SIGN_IN_SUFFIX}":
        return "the command test of the engine makes and removes it"
    if LEFT_BY_A_RESTORE.fullmatch(name):
        return "a restore that broke off left it, and the next one removes it"
    return ""


def operated_by(claim: dict[str, Any]) -> str:
    """
    Args:
        claim: a claim as the cluster lists it.

    Returns:
        The cluster of the operator it belongs to, empty for every other claim.

    Raises:
        BackupError: this is no name of an object.
    """
    name = (claim["metadata"].get("labels") or {}).get(ENGINE_LABEL, "")
    if name and not OBJECT_NAME.fullmatch(name):
        raise BackupError(f"{name_of(claim)} belongs to {name!r}, which is no name")
    return name


def writer(cluster: Cluster, role: str, name: str) -> Pod:
    """
    Args:
        cluster: the cluster.
        role: the role id of the engine, which is also its namespace.
        name: the name of the cluster of the operator.

    Returns:
        The one instance that takes writes and holds every confirmed one.

    Raises:
        BackupError: there is none, or there are two.
    """
    if not OBJECT_NAME.fullmatch(name):
        raise BackupError(f"{name!r} is no name of an engine")
    ready = [
        name_of(pod)
        for pod in cluster.listed(role, "pods", {ENGINE_LABEL: name, **WRITER})
        if "Ready" in reached(pod) and "deletionTimestamp" not in pod["metadata"]
    ]
    if len(ready) != 1:
        raise BackupError(f"{role}/{name} has {len(ready)} writers that are ready")
    return Pod(role, ready[0], ENGINE, SHELL)


def _answer(cluster: Cluster, pod: Pod, database: str, query: str) -> Any:
    said: list[bytes] = []
    asked = (database, statement(query))
    seconds = cluster.answer_seconds
    cluster.pull(pod, "ask_postgres.sh", *asked, sink=said.append, seconds=seconds)
    try:
        return json.loads(b"".join(said))
    except ValueError as exc:
        raise BackupError(f"{pod.name} gave no answer about {database}") from exc


def databases_of(cluster: Cluster, role: str, name: str, seconds: int) -> list[str]:
    """
    Args:
        cluster: the cluster.
        role: the role id of the engine.
        name: the name of the cluster of the operator.
        seconds: how long it may take until a writer answers. When its server is
            lost, the cluster goes on naming the old one for a while.

    Returns:
        Every database the engine holds, whatever its name looks like.

    Raises:
        BackupError: no writer answered in time.
    """
    problem = ""

    def look() -> list[str]:
        nonlocal problem
        try:
            pod = writer(cluster, role, name)
            return _answer(cluster, pod, MAINTENANCE, "databases.sql")
        except BackupError as exc:
            problem = str(exc)
            return []

    return cluster.wait(seconds, look, lambda: problem)


def check_owners(cluster: Cluster, databases: Iterable[Central]) -> None:
    """
    Args:
        cluster: the cluster.
        databases: databases to replace. Their engines answer.

    Raises:
        BackupError: an administrator owns one, so its SQL would run with all
            rights in the engine.
    """
    for database in databases:
        pod = writer(cluster, database.role, database.cluster)
        if database.name in _answer(cluster, pod, MAINTENANCE, "administrators.sql"):
            raise BackupError(
                f"an administrator owns the database {database.name}, and SQL of a "
                "backup never runs with such a login"
            )


def odd_names(names: Iterable[Any]) -> list[Any]:
    """
    Args:
        names: names of databases or extensions, from the cluster or a manifest.

    Returns:
        Those that could mean something else as a folder or in SQL.
    """
    return [
        name
        for name in names
        if not isinstance(name, str) or not SQL_NAME.fullmatch(name)
    ]


def check_name(name: Any) -> str:
    """
    Args:
        name: the name of a database or an extension.

    Raises:
        BackupError: it is an odd one.
    """
    if odd_names([name]):
        raise BackupError(f"{name!r} is no name a backup can use")
    return name


def extensions_of(cluster: Cluster, pod: Pod, database: str) -> list[str]:
    """
    Args:
        cluster: the cluster.
        pod: the writer.
        database: one of its databases.

    Returns:
        The extensions its tables may need.

    Raises:
        BackupError: a restore could not bring one back to its place.
    """
    found = _answer(cluster, pod, database, "extensions.sql")
    names = sorted(map(check_name, found))
    for name in names:
        if found[name] not in REACHED_SCHEMAS:
            raise BackupError(
                f"the extension {name} of {database} lies in the schema "
                f"{found[name]!r}, and a restore brings it back into public only"
            )
    return names
