from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from utils.failover.checker import INTERVAL_S, TIMEOUT_S
from utils.kubernetes.probe.pods import NOBODY
from utils.kubernetes.servers import asks_names

if TYPE_CHECKING:
    from collections.abc import Mapping

POSTGRES = "postgres"
TEST_LABEL = "infinito.nexus/test"
SCRIPTS = "/scripts"
SECRETS = "/secrets"
SCRATCH = "/tmp"  # noqa: S108 - empty volume inside the pod of the client
SIGNAL_FILE = f"{SCRATCH}/next"
WRITER = "writer"
CUT = "cut"
HELD = ("next", "waiting")
ARRIVING = "arriving"
ASKED = ("next", ARRIVING)
HELD_PREFIX = "held-"


@dataclass(frozen=True)
class Client:
    """
    Args:
        name: the name of its pod within the round.
        kind: ``writer``, ``arriving`` or one of ``HELD``.
        node: the server it runs on.
        target: the key of the connection it uses.
    """

    name: str
    kind: str
    node: str
    target: str


def cast(
    writer_node: str,
    client_node: str,
    *,
    cut: bool,
    direct: bool,
    pairs: int,
    kinds: tuple[str, ...],
) -> list[Client]:
    """
    Args:
        writer_node: the server of the writer, which the fault hits.
        client_node: a server that stays.
        cut: whether a client writes from the side of the cut, too.
        direct: whether the clients that hold a connection run a second time,
            without the proxy.
        pairs: how many clients of each kind go through the proxy.
        kinds: the kinds of clients beside the writing one. A client that holds
            a connection keeps its proxy alive for a while, so ``arriving``
            clients run without the others.

    Returns:
        The clients of one round.
    """
    found = [Client(WRITER, WRITER, client_node, "proxy")]
    found += [
        Client(f"{HELD_PREFIX}{kind}{suffix}", kind, client_node, "proxy")
        for suffix in ("", *(f"-{number}" for number in range(2, pairs + 1)))
        for kind in kinds
    ]
    if direct:
        found += [
            Client(f"direct-{kind}", kind, client_node, "direct") for kind in kinds
        ]
    if cut:
        found.append(Client(CUT, WRITER, writer_node, "address"))
    return found


def connection(
    host: str,
    port: int,
    login: Mapping[str, str],
    database: str,
    place: str = "DATABASE",
) -> str:
    """
    Args:
        host: the name or address of the endpoint.
        port: its port.
        login: ``username`` and ``password`` of the app.
        database: the database of the app.
        place: what the clients call it.

    Returns:
        The shell file both client scripts read.
    """
    fields = {
        "HOST": host,
        "PORT": str(port),
        "USER": login["username"],
        "PASSWORD": login["password"],
        place: database,
    }
    return "".join(f"{key}={shlex.quote(value)}\n" for key, value in fields.items())


def manifests(
    namespace: str,
    round_id: str,
    image: str,
    clients: list[Client],
    scripts: Mapping[str, str],
    connections: Mapping[str, str],
    seconds: int,
    engine: str = POSTGRES,
) -> list[dict[str, Any]]:
    """
    Args:
        namespace: the namespace of an app that uses the engine.
        round_id: names every object of this round.
        image: the image of the engine, which brings its SQL client.
        clients: the clients of the round.
        scripts: the text of ``writer.sh`` and ``held.sh``, and of ``session.sh``
            of the engine and the files it reads.
        connections: the shell file of each target.
        seconds: how long the clients go on at most.
        engine: the name of the engine, as ``writer.sh`` knows it.

    Returns:
        The objects of the round. The passwords are in the Secret only.
    """

    def named(api: str, kind: str, suffix: str, **fields: Any) -> dict[str, Any]:
        return {
            "apiVersion": api,
            "kind": kind,
            "metadata": {
                "name": f"{round_id}-{suffix}",
                "namespace": namespace,
                "labels": {TEST_LABEL: round_id},
            },
            **fields,
        }

    found = [
        named("v1", "ConfigMap", "scripts", data=dict(scripts)),
        named("v1", "Secret", "logins", stringData=dict(connections)),
        named(
            "networking.k8s.io/v1",
            "NetworkPolicy",
            "clients",
            spec={
                "podSelector": {"matchLabels": {TEST_LABEL: round_id}},
                "policyTypes": ["Egress"],
                "egress": [{}],
            },
        ),
    ]
    found += [
        named(
            "v1",
            "Pod",
            client.name,
            spec=_spec(client, round_id, image, seconds, engine),
        )
        for client in clients
    ]
    return found


def _spec(
    client: Client, round_id: str, image: str, seconds: int, engine: str
) -> dict[str, Any]:
    writes = client.kind == WRITER
    settings = {
        "RUN_ID": f"{round_id}-{client.name}",
        "SECRET_FILE": f"{SECRETS}/{client.target}",
        "HOME": SCRATCH,
    }
    if writes:
        settings |= {
            "ENGINE": engine,
            "DURATION_S": str(seconds),
            "INTERVAL_S": str(INTERVAL_S),
            "TIMEOUT_S": str(TIMEOUT_S),
        }
    else:
        settings |= {
            "MODE": client.kind,
            "WAIT_S": str(seconds),
            "SIGNAL_FILE": SIGNAL_FILE,
            "STATEMENTS": SCRIPTS,
        }
    return {
        "nodeName": client.node,
        "restartPolicy": "Never",
        "terminationGracePeriodSeconds": 0,
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "dnsConfig": asks_names(),
        "tolerations": [{"operator": "Exists"}],
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": NOBODY,
            "runAsGroup": NOBODY,
            "fsGroup": NOBODY,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "containers": [
            {
                "name": "client",
                "image": image,
                "imagePullPolicy": "IfNotPresent",
                "command": [
                    "/bin/sh",
                    f"{SCRIPTS}/{'writer' if writes else 'held'}.sh",
                ],
                "env": [
                    {"name": key, "value": value} for key, value in settings.items()
                ],
                "resources": {
                    "requests": {"cpu": "50m", "memory": "32Mi"},
                    "limits": {"cpu": "500m", "memory": "128Mi"},
                },
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                    "readOnlyRootFilesystem": True,
                    "capabilities": {"drop": ["ALL"]},
                },
                "volumeMounts": [
                    {"name": "scripts", "mountPath": SCRIPTS, "readOnly": True},
                    {"name": "logins", "mountPath": SECRETS, "readOnly": True},
                    {"name": "scratch", "mountPath": SCRATCH},
                ],
            }
        ],
        "volumes": [
            {"name": "scripts", "configMap": {"name": f"{round_id}-scripts"}},
            {
                "name": "logins",
                "secret": {"secretName": f"{round_id}-logins", "defaultMode": 0o440},
            },
            {"name": "scratch", "emptyDir": {}},
        ],
    }
