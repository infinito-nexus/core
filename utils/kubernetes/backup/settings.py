from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


@dataclass(frozen=True)
class Database:
    """
    Attributes:
        service: the Deployment it runs in.
        engine: ``postgres`` or ``mariadb``.
        claim: the claim that holds its files, which are not copied.
    """

    service: str
    engine: str
    claim: str


def is_database(claim: str) -> bool:
    """
    Args:
        claim: what a backup holds of a role, by its name.

    Returns:
        Whether it is a database of a central engine. Kubernetes allows no
        underscore in the name of a claim.
    """
    return "_" in claim


@dataclass(frozen=True, order=True)
class Place:
    """
    Attributes:
        role: the role of a central engine, which is also its namespace.
        engine: ``postgres``, ``mariadb`` or ``openldap``.
        cluster: the name the cluster knows the engine by.
    """

    role: str
    engine: str
    cluster: str

    def __str__(self) -> str:
        return f"{self.role}/{self.cluster}"


@dataclass(frozen=True)
class Central:
    """
    Attributes:
        role: the role of the engine, which is also its namespace.
        cluster: the name the cluster knows the engine by.
        engine: ``postgres``, ``mariadb`` or ``openldap``.
        name: the name of the database in it. OpenLDAP has one directory for all
            apps, so it belongs to the role of the engine itself.
    """

    role: str
    cluster: str
    engine: str
    name: str

    @property
    def place(self) -> Place:
        return Place(self.role, self.engine, self.cluster)

    @property
    def service(self) -> str:
        return self.name

    @property
    def claim(self) -> str:
        """
        Returns:
            What a backup calls it beside the claims of an app.
        """
        return f"{self.engine}_{self.name}"


@dataclass(frozen=True)
class App:
    """
    Attributes:
        role: the role id, which is also the namespace.
        left_out: the claims its role declares ``backup: false`` for.
        unsaved: the services that declare ``backup.disabled: true``. A claim
            that only they mount is not saved.
        running: the services that declare ``backup.stop_required: false`` and
            run on while their volumes are read.
        databases: the databases it brings itself, which get a dump.
        central: its databases in an engine that several apps share. They get a
            dump as well.
    """

    role: str
    left_out: frozenset[str] = frozenset()
    unsaved: frozenset[str] = frozenset()
    running: frozenset[str] = frozenset()
    databases: tuple[Database, ...] = ()
    central: tuple[Central, ...] = ()

    def dumps(self) -> dict[str, Database | Central]:
        return {
            database.claim: database for database in (*self.databases, *self.central)
        }


@dataclass(frozen=True)
class Settings:
    """
    Attributes:
        kubectl: the command with the arguments that choose the cluster.
        image: the image of the pod that reads or writes a volume.
        backups: the root folder of all backups of this host.
        repository: the folder of this kind of backup below the host's own.
        reserve_percent: the part of the disk a backup leaves free.
        answer_seconds: how long the cluster may take to answer a call.
        start_seconds: how long a pod may take to start or to stop.
        copy_seconds: how long a volume or a database may take, and the pod
            that reads or writes a volume lives.
        pod_resources: the ``resources`` of that pod.
        apps: the roles that run in the cluster.
    """

    kubectl: tuple[str, ...]
    image: str
    backups: str
    repository: str
    reserve_percent: int
    answer_seconds: int
    start_seconds: int
    copy_seconds: int
    pod_resources: Mapping[str, Mapping[str, str]]
    apps: tuple[App, ...]


def _app(role: str, given: Mapping[str, Any]) -> App:
    return App(
        role=role,
        left_out=frozenset(given["left_out"]),
        unsaved=frozenset(given["unsaved"]),
        running=frozenset(given["running"]),
        databases=tuple(Database(**entry) for entry in given["databases"]),
        central=tuple(Central(**entry) for entry in given["central"]),
    )


def load(path: Path) -> Settings:
    """
    Args:
        path: the file the deploy wrote, a JSON object with every field of
            ``Settings``. ``apps`` maps a role to the fields of its ``App``.

    Returns:
        The settings, the apps sorted by their name.
    """
    with path.open(encoding="utf-8") as written:
        given = json.load(written)
    apps = given.pop("apps")
    return Settings(
        **{**given, "kubectl": tuple(given["kubectl"])},
        apps=tuple(_app(role, apps[role]) for role in sorted(apps)),
    )
