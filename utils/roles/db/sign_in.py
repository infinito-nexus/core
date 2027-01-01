"""The client of a command test that signs in to a central engine as an app does."""

from __future__ import annotations

from base64 import b64encode
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import namespace_labels
from utils.kubernetes.policy import namespaces, role_policy
from utils.kubernetes.probe.pods import NOBODY
from utils.kubernetes.stack import PART_LABEL
from utils.kubernetes.status import SIGN_IN_SUFFIX
from utils.roles.db.cluster.objects import confined, named, resources, tcp
from utils.roles.db.cluster.proxy import entry

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

CLIENT = "client"
HELD_UNDER = "password"


def listed(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"apiVersion": "v1", "kind": "List", "items": items}


def consumer_name(role: str) -> str:
    """
    Args:
        role: the role id of the engine.

    Returns:
        The name of the consumer that exists for one test, of its namespace, its
        login and its database.
    """
    return f"{role}{SIGN_IN_SUFFIX}"


def client_manifests(
    role: str,
    settings: Mapping[str, Any],
    password: str,
    command: Sequence[str],
    environment: Mapping[str, str],
    read_from: str,
) -> dict[str, Any]:
    """
    Args:
        role: the role id of the engine, which is also its namespace.
        settings: the ``image`` with the SQL client, the ``port``, the
            ``dns_rule``, how many ``seconds`` the client may take, and its
            ``cpus``, ``mem_limit`` and ``mem_reservation``.
        password: the password of the consumer.
        command: the call of the SQL client.
        environment: its variables without the password.
        read_from: the variable it reads the password from.

    Returns:
        The client as a list of objects. It runs in a namespace of its own and
        takes the way of an app: the name service, the rules of the network, the
        Service of the writer and the proxy.
    """
    name, port = consumer_name(role), settings["port"]
    let_in = entry(role, name, [name], port)
    let_in["metadata"]["labels"][PART_LABEL] = name
    kept = {HELD_UNDER: b64encode(password.encode()).decode()}
    secret = {"secretKeyRef": {"name": CLIENT, "key": HELD_UNDER}}
    variables = [
        *({"name": key, "value": value} for key, value in environment.items()),
        {"name": read_from, "valueFrom": secret},
    ]
    return listed(
        [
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
            named(name, "v1", "Secret", CLIENT, data=kept),
            named(
                name,
                "batch/v1",
                "Job",
                CLIENT,
                spec=_job(settings, command, variables),
            ),
        ]
    )


def _job(
    settings: Mapping[str, Any],
    command: Sequence[str],
    variables: list[dict[str, Any]],
) -> dict[str, Any]:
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
                        "command": list(command),
                        "env": variables,
                        "resources": resources(settings),
                        "securityContext": confined(),
                    }
                ],
            }
        },
    }
