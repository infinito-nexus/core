"""Where a central engine is reached on kubernetes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.roles.applications.config import get

if TYPE_CHECKING:
    from collections.abc import Mapping

WRITER_SUFFIX = "-rw"
CLIENTS = {
    "mariadb": "mariadb --defaults-group-suffix=-writer -uroot",
    "postgres": "psql",
}


def service_host(service: str, role: str) -> str:
    """
    Args:
        service: the name of a Service.
        role: the role id, which is also its namespace.

    Returns:
        The name pods of every namespace reach the Service by.
    """
    return f"{service}.{role}.svc"


def write_host(applications: Mapping[str, Any], role: str, engine: str) -> str:
    """
    Args:
        applications: the merged applications payload.
        role: the engine's role id.
        engine: the engine's service key.

    Returns:
        The host of the Service that follows the engine's primary.

    Raises:
        ValueError: the role names no such Service.
    """
    path = f"services.{engine}.modes.kubernetes.write_service"
    return service_host(_declared(applications, role, path), role)


def cluster_name(applications: Mapping[str, Any], role: str, engine: str) -> str:
    """
    Args:
        applications: the merged applications payload.
        role: the engine's role id.
        engine: the engine's service key.

    Returns:
        The name the operator knows the engine by.

    Raises:
        ValueError: the role names no cluster.
    """
    return _declared(applications, role, f"services.{engine}.cluster.name")


def admin_call(applications: Mapping[str, Any], role: str, engine: str) -> str:
    """
    Args:
        applications: the merged applications payload.
        role: the engine's role id.
        engine: the engine's service key.

    Returns:
        The command that runs the SQL client of the engine in the pod of the
        writer. It connects as the administrator over the local socket, so no
        password is needed; ``-U`` of psql picks another login. SQL on its
        input that ends at once loses nothing on the way. An instance of MariaDB
        that is not the writer refuses the call before its first statement.

    Raises:
        ValueError: the role has no such client in this mode, or it names no
            cluster.
    """
    if engine not in CLIENTS:
        raise ValueError(f"{role} has no SQL client on kubernetes yet")
    name = cluster_name(applications, role, engine)
    writer = service_host(f"{name}{WRITER_SUFFIX}", role)
    return f"container exec -i {writer} {CLIENTS[engine]}"


def _declared(applications: Mapping[str, Any], role: str, path: str) -> str:
    found = get(applications, role, path, strict=False, default="")
    if not found:
        raise ValueError(f"{role} declares no {path} in its meta")
    return str(found)
