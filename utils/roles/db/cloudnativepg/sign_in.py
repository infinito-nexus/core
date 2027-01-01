from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.roles.db.cloudnativepg.apps import consumer_manifests
from utils.roles.db.kubernetes import service_host
from utils.roles.db.sign_in import client_manifests, consumer_name, listed

if TYPE_CHECKING:
    from collections.abc import Mapping


def sign_in_manifests(
    role: str, settings: Mapping[str, Any], password: str
) -> dict[str, Any]:
    """
    Args:
        role: the role id of the engine, which is also its namespace.
        settings: ``name`` of the cluster, the ``write_service``, the
            ``statement`` of the client, and what
            :func:`utils.roles.db.sign_in.client_manifests` takes.
        password: the password of the consumer.

    Returns:
        A consumer that exists for one test: its ``name``, and ``login``,
        ``database`` and ``client`` as lists of objects, applied in this order.
        The operator drops the login and the database with their objects.
    """
    name = consumer_name(role)
    given = consumer_manifests(
        role,
        settings,
        {
            "application": name,
            "username": name,
            "password": password,
            "database": name,
            "extensions": [],
        },
    )
    (login,), (database,) = given["waves"]
    login["spec"]["databaseRoleReclaimPolicy"] = "delete"
    database["spec"]["databaseReclaimPolicy"] = "delete"
    client = client_manifests(
        role,
        settings,
        password,
        command=[
            "psql",
            "--no-psqlrc",
            "--no-password",
            "--quiet",
            "--tuples-only",
            "--no-align",
            f"--command={settings['statement']}",
        ],
        environment={
            "PGHOST": service_host(settings["write_service"], role),
            "PGPORT": str(settings["port"]),
            "PGUSER": name,
            "PGDATABASE": name,
        },
        read_from="PGPASSWORD",
    )
    return {
        "name": name,
        "login": listed([*given["base"], login]),
        "database": listed([database]),
        "client": client,
    }
