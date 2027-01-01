"""The pods of the central MariaDB on Kubernetes."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from utils.roles.db.cluster.election import (
    election,
    goes_round,
    rights,
    variables,
    writer,
)
from utils.roles.db.cluster.instances import (
    DATA,
    WORKLOAD,
    engine_manifests,
    held_back,
    held_file,
    instance_names,
    links,
)
from utils.roles.db.cluster.objects import confined, resources
from utils.roles.db.kubernetes import WRITER_SUFFIX
from utils.roles.db.logins import logins_manifest, logins_name

if TYPE_CHECKING:
    from collections.abc import Mapping

MARIADB = "mariadb"
SETTINGS = "settings"
LOGINS = "logins"
FIRST = "first"
RELEASE_MARK = "infinito.nexus/release"


def empty_notes(name: str, instances: int) -> list[str]:
    """
    Args:
        name: the name of the cluster.
        instances: how many instances it has.

    Returns:
        The Leases in which an instance says that it is empty. Their names are
        those of ``build_note`` in ``infinito_elector``.
    """
    return [f"{name}-empty-{item}" for item in instance_names(name, instances)]


def _environment(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    name, instances = settings["name"], settings["instances"]
    return variables(
        {
            "ELECTOR_HOST_ID": "metadata.name",
            "ELECTOR_POD": "metadata.name",
            "POD_INDEX": "metadata.labels['apps.kubernetes.io/pod-index']",
        },
        {
            "ELECTOR_PEERS": ",".join(instance_names(name, instances)),
            "ELECTOR_PEER_ADDRESSES": links(name, instances),
            **election(role, name, MARIADB, settings["instance_ports"]["writer"]),
            **settings["environment"],
        },
    )


def _volumes(settings: Mapping[str, Any], config: str) -> list[tuple[Any, list[Any]]]:
    """
    Returns:
        Each volume of the pod with the places the container finds it at.
    """
    logins = {"secretName": logins_name(settings["name"]), "defaultMode": 0o440}
    first = [{"key": key, "path": key} for key in settings["first_files"]]
    return [
        (
            {"name": SETTINGS, "configMap": {"name": config}},
            [
                {
                    "mountPath": path,
                    "subPath": PurePosixPath(path).name,
                    "readOnly": True,
                }
                for path in settings["files"]
            ],
        ),
        (
            {"name": LOGINS, "secret": logins},
            [{"mountPath": settings["logins_folder"], "readOnly": True}],
        ),
        (
            {"name": FIRST, "secret": {**logins, "items": first}},
            [{"mountPath": settings["first_folder"], "readOnly": True}],
        ),
        *(
            ({"name": f"scratch-{number}", "emptyDir": {}}, [{"mountPath": path}])
            for number, path in enumerate(settings["scratch"])
        ),
    ]


def _pod(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    name, ports = settings["name"], settings["instance_ports"]
    instances = settings["instances"]
    texts = {PurePosixPath(path).name: text for path, text in settings["files"].items()}
    config = held_file(role, "ConfigMap", SETTINGS, texts)
    volumes = _volumes(settings, config["metadata"]["name"])
    return {
        "serviceAccountName": name,
        "sysctls": {},
        "objects": [
            config,
            logins_manifest(role, settings),
            *rights(role, name, instances, empty_notes(name, instances)),
            writer(role, name, f"{name}{WRITER_SUFFIX}", MARIADB, ports[MARIADB]),
        ],
        "volumes": [volume for volume, _places in volumes],
        "containers": [
            {
                "name": MARIADB,
                "image": settings["image"],
                "imagePullPolicy": "IfNotPresent",
                "args": list(settings["arguments"]),
                "env": _environment(role, settings),
                "ports": [
                    {"name": key, "containerPort": port} for key, port in ports.items()
                ],
                "resources": resources(settings["sizes"]),
                "readinessProbe": {
                    "httpGet": {"path": "/ready", "port": ports["writer"]},
                    "periodSeconds": 2,
                    "timeoutSeconds": 2,
                    "failureThreshold": 3,
                },
                "livenessProbe": goes_round(),
                "terminationMessagePolicy": "FallbackToLogsOnError",
                "securityContext": confined(),
                "volumeMounts": [
                    {"name": DATA, "mountPath": settings["data_folder"]},
                    *(
                        {"name": volume["name"], **place}
                        for volume, places in volumes
                        for place in places
                    ),
                ],
            }
        ],
    }


def _whole(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    ports = settings["instance_ports"]
    return {
        **settings,
        "port_name": MARIADB,
        "internal": {},
        "proxy_ports": [ports[MARIADB], ports["writer"]],
        "pod": _pod(role, settings),
        "proxy": {**settings["proxy"], "is_secret": False},
    }


def mariadb_manifests(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: what :func:`utils.roles.db.cluster.instances.engine_manifests`
            takes, without the pod and the passwords the instances use among
            themselves. Beside that the ``image``, the ``release`` of its data,
            the ``arguments`` of the server, the ``environment`` of its programs,
            the ``sizes``, the ``data_folder``, ``files`` as a text by its path,
            ``logins`` as a text by its name below ``logins_folder``, of which
            ``first_files`` also stand in ``first_folder`` for a new database,
            and as ``scratch`` the folders it may write to beside its data.

    Returns:
        ``base`` and ``waves`` of the engine. Each pod runs MariaDB and the
        program that picks the writer by a Lease. A new password of the instances
        restarts none of them: they read it from a file that stays in its place.
    """
    found = engine_manifests(role, _whole(role, settings))
    instances = found["waves"][0][0]
    instances["metadata"]["annotations"][RELEASE_MARK] = str(settings["release"])
    return found


def mariadb_held_back(role: str, settings: Mapping[str, Any]) -> list[str]:
    return held_back(role, _whole(role, settings))


def mariadb_gaps(settings: Mapping[str, Any]) -> list[str]:
    """
    Args:
        settings: ``release`` and ``instances`` as :func:`mariadb_manifests` takes
            them, and what exists already as ``held``.

    Returns:
        A line for each reason why the instances that hold data cannot become
        what the settings ask for. MariaDB copies between two releases in one
        direction only, and a second number of instances would count its votes
        among other ones.
    """
    lines = []
    for item in settings["held"]:
        if item["kind"] != WORKLOAD:
            continue
        name = item["metadata"]["name"]
        release = (item["metadata"].get("annotations") or {}).get(RELEASE_MARK)
        if release != str(settings["release"]):
            lines.append(
                f"{name} holds data of the release {release}, and the role runs "
                f"{settings['release']}"
            )
        if item["spec"]["replicas"] != int(settings["instances"]):
            lines.append(
                f"{name} has {item['spec']['replicas']} instances, and the settings "
                f"ask for {settings['instances']}"
            )
    return lines
