from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup import directory
from utils.kubernetes.backup.cluster import OBJECT_NAME, SHELL, Pod
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.backup.programs import statement
from utils.kubernetes.backup.replay import LEFT_BY_A_RESTORE
from utils.kubernetes.backup.settings import Place
from utils.kubernetes.backup.workloads import name_of
from utils.kubernetes.engines import ENGINES
from utils.kubernetes.model import SERVICE_LABEL
from utils.kubernetes.status import SIGN_IN_SUFFIX, reached

if TYPE_CHECKING:
    from collections.abc import Iterable

    from utils.kubernetes.backup.cluster import Cluster
    from utils.kubernetes.backup.settings import Central
    from utils.kubernetes.engines import Engine

SQL_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}")
REACHED_SCHEMAS = ("public", "pg_catalog")


def engine_of(name: Any) -> Engine:
    """
    Args:
        name: the service key of an engine, from the settings or a manifest.

    Raises:
        BackupError: no backup knows it.
    """
    if name not in ENGINES:
        raise BackupError(f"{name!r} is no engine a backup knows")
    return ENGINES[name]


def kept_by_nobody(database: Central) -> str:
    """
    Args:
        database: one of the databases of an engine.

    Returns:
        Why no backup needs it, empty for every other one.
    """
    if database.name == engine_of(database.engine).maintenance:
        return "the engine itself uses it, and no app does"
    if database.name == f"{database.role}{SIGN_IN_SUFFIX}":
        return "the command test of the engine makes and removes it"
    if LEFT_BY_A_RESTORE.fullmatch(database.name):
        return "a restore that broke off left it, and the next one removes it"
    return ""


def service_of(claim: dict[str, Any]) -> str:
    """
    Args:
        claim: a claim as the cluster lists it.

    Returns:
        The service that made it for each of its instances, empty for others.
    """
    return (claim["metadata"].get("labels") or {}).get(SERVICE_LABEL, "")


def operated_by(role: str, claim: dict[str, Any]) -> Place | None:
    """
    Args:
        role: the role id, which is also the namespace.
        claim: a claim as the cluster lists it.

    Returns:
        The central engine that keeps an instance there, none for every other
        claim.

    Raises:
        BackupError: this is no name of an object.
    """
    marks = claim["metadata"].get("labels") or {}
    for key, engine in ENGINES.items():
        name = engine.cluster_of(marks)
        if name and not OBJECT_NAME.fullmatch(name):
            raise BackupError(f"{name_of(claim)} belongs to {name!r}, which is no name")
        if name:
            return Place(role, key, name)
    return None


def writer(cluster: Cluster, place: Place) -> Pod:
    """
    Args:
        cluster: the cluster.
        place: a central engine.

    Returns:
        The one instance that takes writes and holds every confirmed one.

    Raises:
        BackupError: there is none, or there are two.
    """
    engine, name = engine_of(place.engine), place.cluster
    if not OBJECT_NAME.fullmatch(name):
        raise BackupError(f"{name!r} is no name of an engine")
    marks = {engine.label: name, **engine.writer}
    ready = [
        name_of(pod)
        for pod in cluster.listed(place.role, "pods", marks)
        if "Ready" in reached(pod) and "deletionTimestamp" not in pod["metadata"]
    ]
    if len(ready) != 1:
        raise BackupError(f"{place} has {len(ready)} writers that are ready")
    return Pod(place.role, ready[0], engine.container, SHELL)


def _answer(cluster: Cluster, place: Place, pod: Pod, database: str, query: str) -> Any:
    said: list[bytes] = []
    cluster.pull(
        pod,
        f"ask/{place.engine}.sh",
        database,
        statement(place.engine, query),
        sink=said.append,
        seconds=cluster.answer_seconds,
    )
    try:
        return json.loads(b"".join(said))
    except ValueError as exc:
        raise BackupError(f"{pod.name} gave no answer about {database}") from exc


def databases_of(cluster: Cluster, place: Place, seconds: int) -> list[str]:
    """
    Args:
        cluster: the cluster.
        place: a central engine.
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
            asked = engine_of(place.engine).maintenance
            pod = writer(cluster, place)
            if not asked:
                return [directory.WHOLE]
            return _answer(cluster, place, pod, asked, "databases.sql")
        except BackupError as exc:
            problem = str(exc)
            return []

    return cluster.wait(seconds, look, lambda: problem)


def places_of(cluster: Cluster, place: Place, seconds: int) -> list[str]:
    """
    Args:
        cluster: the cluster.
        place: a central engine.
        seconds: how long it may take until the engine can take a restore.

    Returns:
        The databases a restore can replace.
    """
    if place.engine == directory.ENGINE:
        return directory.places_of(cluster, place.role, place.cluster, seconds)
    return databases_of(cluster, place, seconds)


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
        place = database.place
        asked = engine_of(place.engine).maintenance
        if not asked:
            continue
        pod = writer(cluster, place)
        if database.name in _answer(cluster, place, pod, asked, "administrators.sql"):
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


def extensions_of(cluster: Cluster, pod: Pod, database: Central) -> list[str]:
    """
    Args:
        cluster: the cluster.
        pod: the writer.
        database: one of its databases.

    Returns:
        The extensions its tables may need, none for an engine that has none.

    Raises:
        BackupError: a restore could not bring a part of it back.
    """
    place, name = database.place, database.name
    engine = engine_of(place.engine)
    if not engine.maintenance:
        return []
    if not engine.has_extensions:
        foreign = _answer(cluster, place, pod, name, "foreign.sql")
        if foreign:
            raise BackupError(
                f"{', '.join(map(repr, foreign))} of {name} run with another login "
                "than the one of the app, and a restore gives no app that right"
            )
        return []
    found = _answer(cluster, place, pod, name, "extensions.sql")
    names = sorted(map(check_name, found))
    for extension in names:
        if found[extension] not in REACHED_SCHEMAS:
            raise BackupError(
                f"the extension {extension} of {name} lies in the schema "
                f"{found[extension]!r}, and a restore brings it back into public only"
            )
    return names
