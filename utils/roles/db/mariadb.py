from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.roles.db.kubernetes import service_host
from utils.roles.db.sign_in import client_manifests, consumer_name

if TYPE_CHECKING:
    from collections.abc import Mapping


def sign_in_manifests(
    role: str, settings: Mapping[str, Any], password: str
) -> dict[str, Any]:
    """
    Args:
        role: the role id of the engine, which is also its namespace.
        settings: the ``write_service``, the ``statement`` of the client, and
            what :func:`utils.roles.db.sign_in.client_manifests` takes.
        password: the password of the consumer.

    Returns:
        The client of a consumer that exists for one test. Its login and its
        database, both named :func:`utils.roles.db.sign_in.consumer_name`, come
        from SQL.
    """
    name = consumer_name(role)
    return client_manifests(
        role,
        settings,
        password,
        command=[
            "mariadb",
            "--no-defaults",
            f"--host={service_host(settings['write_service'], role)}",
            f"--port={settings['port']}",
            f"--user={name}",
            f"--database={name}",
            "--batch",
            "--skip-column-names",
            "--skip-ssl-verify-server-cert",
            f"--execute={settings['statement']}",
        ],
        environment={},
        read_from="MYSQL_PWD",
    )
