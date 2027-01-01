from __future__ import annotations

from base64 import b64encode
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import content_name, dns_label
from utils.kubernetes.stack import PART_LABEL
from utils.roles.db.cloudnativepg.objects import API
from utils.roles.db.cluster.objects import labels_of, named

if TYPE_CHECKING:
    from collections.abc import Mapping


def consumer_manifests(
    role: str, settings: Mapping[str, Any], consumer: Mapping[str, Any]
) -> dict[str, Any]:
    """
    Args:
        role: the role id of the engine, which is also the namespace.
        settings: the ``name`` of the cluster.
        consumer: the app as ``application``, its ``username`` and ``password``,
            the name of its ``database`` and the ``extensions`` it declares.

    Returns:
        ``base`` and ``waves`` with the login and the database of one app. Both
        stay in the engine when the objects go. Only the app itself may connect
        to its database. The name of the Secret follows its content, so a new
        password gives a new one. An app without extensions has no list of them:
        the operator drops an empty one, and the next deploy would add it again.
    """
    labels = {**labels_of(role), PART_LABEL: consumer["application"]}
    login = dns_label(consumer["username"], labels[PART_LABEL])
    held = {key: str(consumer[key]).encode() for key in ("username", "password")}
    secret = content_name(f"{login}-login", held)
    listed = [{"name": name} for name in consumer["extensions"]]
    extensions = {"extensions": listed} if listed else {}

    def owned(api: str, kind: str, name: str, **fields: Any) -> dict[str, Any]:
        item = named(role, api, kind, name, **fields)
        item["metadata"]["labels"] = dict(labels)
        return item

    cluster_name = {"name": settings["name"]}
    return {
        "base": [
            owned(
                "v1",
                "Secret",
                secret,
                type="kubernetes.io/basic-auth",
                immutable=True,
                data={key: b64encode(value).decode() for key, value in held.items()},
            )
        ],
        "waves": [
            [
                owned(
                    API,
                    "DatabaseRole",
                    login,
                    spec={
                        "cluster": cluster_name,
                        "name": consumer["username"],
                        "login": True,
                        "passwordSecret": {"name": secret},
                        "databaseRoleReclaimPolicy": "retain",
                    },
                )
            ],
            [
                owned(
                    API,
                    "Database",
                    dns_label(consumer["database"], labels[PART_LABEL]),
                    spec={
                        "cluster": cluster_name,
                        "name": consumer["database"],
                        "owner": consumer["username"],
                        "databaseReclaimPolicy": "retain",
                        "permissions": {
                            "connect": [{"name": "public", "type": "revoke"}]
                        },
                        **extensions,
                    },
                )
            ],
        ],
    }
