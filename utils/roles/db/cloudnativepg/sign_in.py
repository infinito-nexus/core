from __future__ import annotations

from base64 import b64encode
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import namespace_labels
from utils.kubernetes.policy import namespaces, role_policy
from utils.kubernetes.probe.pods import NOBODY
from utils.kubernetes.stack import PART_LABEL
from utils.kubernetes.status import SIGN_IN_SUFFIX
from utils.roles.db.cloudnativepg.apps import consumer_manifests
from utils.roles.db.cloudnativepg.engine import entry
from utils.roles.db.cloudnativepg.objects import named, resources, tcp
from utils.roles.db.kubernetes import service_host

if TYPE_CHECKING:
    from collections.abc import Mapping

CLIENT = "client"
HELD_UNDER = "password"


def _listed(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"apiVersion": "v1", "kind": "List", "items": items}


def sign_in_manifests(
    role: str, settings: Mapping[str, Any], password: str
) -> dict[str, Any]:
    """
    Args:
        role: the role id of the engine, which is also its namespace.
        settings: ``name`` of the cluster, the ``image`` with the SQL client, the
            ``port``, the ``write_service``, the ``dns_rule``, the ``statement``
            of the client, how many ``seconds`` it may take, and its ``cpus``,
            ``mem_limit`` and ``mem_reservation``.
        password: the password of the consumer.

    Returns:
        A consumer that exists for one test: its ``name``, and ``login``,
        ``database`` and ``client`` as lists of objects, applied in this order.
        The client runs in a namespace of its own and takes the way of an app:
        the name service, the rules of the network, the Service of the writer and
        the proxy. The operator drops the login and the database with their
        objects.
    """
    name, port = f"{role}{SIGN_IN_SUFFIX}", settings["port"]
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
    let_in = entry(role, name, [name], port)
    let_in["metadata"]["labels"][PART_LABEL] = name
    client = [
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {"name": name, "labels": namespace_labels(name)},
        },
        role_policy(
            name,
            "closed",
            {},
            policyTypes=["Ingress", "Egress"],
            egress=[
                dict(settings["dns_rule"]),
                {"to": [namespaces([role])], "ports": tcp(port)},
            ],
        ),
        let_in,
        named(
            name,
            "v1",
            "Secret",
            CLIENT,
            data={HELD_UNDER: b64encode(password.encode()).decode()},
        ),
        named(name, "batch/v1", "Job", CLIENT, spec=_job(role, name, settings)),
    ]
    return {
        "name": name,
        "login": _listed([*given["base"], login]),
        "database": _listed([database]),
        "client": _listed(client),
    }


def _job(role: str, name: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    plain = {
        "PGHOST": service_host(settings["write_service"], role),
        "PGPORT": str(settings["port"]),
        "PGUSER": name,
        "PGDATABASE": name,
    }
    secret = {"secretKeyRef": {"name": CLIENT, "key": HELD_UNDER}}
    return {
        "backoffLimit": 3,
        "activeDeadlineSeconds": settings["seconds"],
        "template": {
            "spec": {
                "restartPolicy": "OnFailure",
                "automountServiceAccountToken": False,
                "enableServiceLinks": False,
                "terminationGracePeriodSeconds": 0,
                "securityContext": {
                    "runAsNonRoot": True,
                    "runAsUser": NOBODY,
                    "runAsGroup": NOBODY,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "containers": [
                    {
                        "name": CLIENT,
                        "image": settings["image"],
                        "imagePullPolicy": "IfNotPresent",
                        "command": [
                            "psql",
                            "--no-psqlrc",
                            "--no-password",
                            "--quiet",
                            "--tuples-only",
                            "--no-align",
                            f"--command={settings['statement']}",
                        ],
                        "env": [
                            *(
                                {"name": key, "value": value}
                                for key, value in plain.items()
                            ),
                            {"name": "PGPASSWORD", "valueFrom": secret},
                        ],
                        "resources": resources(settings),
                        "securityContext": {
                            "allowPrivilegeEscalation": False,
                            "readOnlyRootFilesystem": True,
                            "capabilities": {"drop": ["ALL"]},
                        },
                    }
                ],
            }
        },
    }
