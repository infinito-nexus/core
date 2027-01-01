"""The pods of the central OpenLDAP on Kubernetes."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from utils.roles.db.cluster.election import election, rights, variables, writer
from utils.roles.db.cluster.instances import (
    DATA,
    WORKLOAD,
    engine_manifests,
    held_back,
    held_file,
    instance_names,
    is_outdated_inside,
    links,
)
from utils.roles.db.cluster.objects import confined, resources
from utils.roles.openldap_ha import DATA_DATABASE_DN, render_cn_config

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

OPENLDAP = "openldap"
SCRIPTS = "scripts"
SECRETS = "secrets"
RUN = "run"
SCRIPT_FOLDER = "/scripts"
SECRET_FOLDER = "/run/secrets/openldap"  # noqa: S105 - a folder, no password
DATA_FOLDER = "/var/lib/ldap"
RUN_FOLDER = "/run/slapd"
REPLICA_FILE = "replica_password"
ROOT_FILE = "root_password"
REPLICA_DN = "cn=@GENERATION@,cn=replication"
DIRECTORY = "GENERATION"
NAME = re.compile(r"[0-9a-f]{16}")
END = "end"
LEAST_BUFFER = 4096


class DirectoryError(ValueError):
    pass


def directory_of(held: Sequence[Mapping[str, Any]], name: str) -> str:
    """
    Args:
        held: the StatefulSets and the pods that exist already.
        name: the name of the cluster.

    Returns:
        The name of the directory the cluster holds, empty while it has none. A
        restore writes a new one there, so a deploy hands on what it reads.

    Raises:
        DirectoryError: this is no name of a directory.
    """
    for item in held:
        if item["kind"] != WORKLOAD or item["metadata"]["name"] != name:
            continue
        for container in item["spec"]["template"]["spec"]["containers"]:
            for entry in container.get("env") or ():
                if container["name"] == OPENLDAP and entry["name"] == DIRECTORY:
                    found = entry.get("value") or ""
                    if found and not NAME.fullmatch(found):
                        raise DirectoryError(f"{found!r} is no name of a directory")
                    return found
    return ""


def held_directories(answers: Iterable[str]) -> list[list[str]]:
    """
    Args:
        answers: what ``state.sh`` printed in each instance.

    Returns:
        The names of the directories each instance holds complete.

    Raises:
        DirectoryError: an instance did not give a whole answer.
    """
    found = []
    for answer in answers:
        *names, last = answer.split() or [""]
        if last != END or not all(map(NAME.fullmatch, names)):
            raise DirectoryError("an instance did not say which directory it holds")
        found.append(names)
    return found


def lost_directory(name: str, instances: int, held: Sequence[list[str]]) -> bool:
    """
    Args:
        name: the directory the cluster holds, empty while it has none.
        instances: how many instances the cluster has.
        held: what ``held_directories`` says.

    Returns:
        Whether every instance answered and none of them holds it any more.
    """
    return (
        bool(name) and len(held) == instances and not any(name in own for own in held)
    )


def first_directory(instances: int, held: Sequence[list[str]]) -> str:
    """
    Args:
        instances: how many instances the cluster has.
        held: what ``held_directories`` says about a cluster that names no
            directory.

    Returns:
        The one directory that lies on its volumes already, because a deploy
        broke off or somebody deleted the StatefulSet. Empty when every instance
        is empty, so that the first one may be made.

    Raises:
        DirectoryError: an instance did not answer, or they hold different ones.
    """
    names = sorted({name for own in held for name in own})
    if len(held) != instances:
        raise DirectoryError(
            f"{len(held)} of {instances} instances say what they hold, and the first "
            "directory is made only when all of them are empty"
        )
    if len(names) > 1:
        raise DirectoryError(
            f"the instances hold {', '.join(names)}, and nothing says which one counts"
        )
    return "".join(names)


def _environment(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    name, ports = settings["name"], settings["instance_ports"]
    plain = {
        "SCRIPTS": SCRIPT_FOLDER,
        "INSTANCES": links(name, settings["instances"]),
        "CLUSTER": name,
        DIRECTORY: settings["directory"],
        "DATA_FOLDER": DATA_FOLDER,
        "RUN_FOLDER": RUN_FOLDER,
        "TMPDIR": RUN_FOLDER,
        "SECRETS": SECRET_FOLDER,
        "SUFFIX": settings["tree"]["suffix"],
        "INSTANCE_PORT": ports["instance"],
        "ANSWER_SECONDS": settings["answer_seconds"],
        "LOG_LEVEL": settings["log_level"],
        "OPEN_FILES": settings["open_files"],
        "LEAVE_SECONDS": settings["leave_seconds"],
        **election(role, name, OPENLDAP, ports["writer"]),
        "ELECTOR_LDAP_DATABASE_DN": DATA_DATABASE_DN,
    }
    told = {
        "ORDINAL": "metadata.labels['apps.kubernetes.io/pod-index']",
        "OWN_ADDRESS": "status.podIP",
        "ELECTOR_POD": "metadata.name",
    }
    return variables(told, plain)


def server_settings(
    tree: Mapping[str, Any],
    name: str,
    names: Sequence[str],
    *,
    port: int,
    folder: str,
    owner: str,
    send_seconds: int,
    send_buffer: int,
) -> str:
    """
    Args:
        tree: ``tree`` of :func:`openldap_manifests`.
        name: the instance.
        names: all instances.
        port: the one they answer each other on.
        folder: its volume.
        owner: the one local login that may change everything.
        send_seconds: as in :func:`openldap_manifests`.
        send_buffer: as there.

    Returns:
        The settings of the server, with places for the directory and the
        passwords. It saves how far it is with every write.
    """
    return render_cn_config(
        **tree,
        host_id=name,
        host_ids=names,
        peer_template=f"ldap://{{host}}:{port}",
        replica_dn=REPLICA_DN,
        data_dir=f"{folder}/@{DIRECTORY}@",
        owner_dn=owner,
        send_seconds=send_seconds,
        send_buffer=send_buffer,
    )


def _secrets(settings: Mapping[str, Any]) -> dict[str, str]:
    """
    Returns:
        The settings of each instance and the passwords, by the names of their
        files. The instance fills in the passwords and the name of the directory.
    """
    names = instance_names(settings["name"], settings["instances"])
    uid, _, gid = str(settings["user"]).partition(":")
    port = settings["instance_ports"]["instance"]
    return {
        ROOT_FILE: settings["root_password"],
        REPLICA_FILE: settings["internal"][REPLICA_FILE],
        **{
            f"{name}.ldif": server_settings(
                settings["tree"],
                name,
                names,
                port=port,
                folder=DATA_FOLDER,
                owner=f"gidNumber={gid}+uidNumber={uid},cn=peercred,cn=external,cn=auth",
                send_seconds=int(settings["send_seconds"]),
                send_buffer=int(settings["send_buffer"]),
            )
            for name in names
        },
    }


def _script(name: str) -> list[str]:
    return ["/bin/bash", f"{SCRIPT_FOLDER}/{name}"]


def _pod(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    scripts = held_file(role, "ConfigMap", SCRIPTS, settings["scripts"])
    secrets = held_file(role, "Secret", SECRETS, _secrets(settings))
    name, port = settings["name"], settings["instance_ports"]["instance"]
    most = int(settings["receive_buffer"])
    receives = (LEAST_BUFFER, most, most)
    return {
        "serviceAccountName": name,
        "sysctls": {"net.ipv4.tcp_rmem": " ".join(map(str, receives))},
        "objects": [
            scripts,
            secrets,
            *rights(role, name, settings["instances"]),
            writer(role, name, f"{name}-writer", OPENLDAP, port),
        ],
        "volumes": [
            {"name": RUN, "emptyDir": {"medium": "Memory", "sizeLimit": "16Mi"}},
            {"name": SCRIPTS, "configMap": {"name": scripts["metadata"]["name"]}},
            {
                "name": SECRETS,
                "secret": {
                    "secretName": secrets["metadata"]["name"],
                    "defaultMode": 0o440,
                },
            },
        ],
        "containers": [
            {
                "name": OPENLDAP,
                "image": settings["image"],
                "imagePullPolicy": "IfNotPresent",
                "command": ["/usr/bin/tini", "--", *_script("openldap.sh")],
                "env": _environment(role, settings),
                "ports": [
                    {"name": key, "containerPort": port}
                    for key, port in settings["instance_ports"].items()
                ],
                "resources": resources(settings["sizes"]),
                "readinessProbe": {
                    "exec": {"command": _script("ready.sh")},
                    "periodSeconds": 2,
                    "timeoutSeconds": 5,
                    "failureThreshold": 2,
                },
                "livenessProbe": {
                    "exec": {"command": _script("alive.sh")},
                    "periodSeconds": 5,
                    "timeoutSeconds": 5,
                    "failureThreshold": 4,
                },
                "terminationMessagePolicy": "FallbackToLogsOnError",
                "securityContext": confined(),
                "volumeMounts": [
                    {"name": DATA, "mountPath": DATA_FOLDER},
                    {"name": RUN, "mountPath": RUN_FOLDER},
                    {"name": SCRIPTS, "mountPath": SCRIPT_FOLDER, "readOnly": True},
                    {"name": SECRETS, "mountPath": SECRET_FOLDER, "readOnly": True},
                ],
            }
        ],
    }


def _whole(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **settings,
        "port_name": OPENLDAP,
        "proxy_ports": list(settings["instance_ports"].values()),
        "pod": _pod(role, settings),
        "proxy": {**settings["proxy"], "is_secret": False},
    }


def openldap_manifests(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        settings: what :func:`utils.roles.db.cluster.instances.engine_manifests`
            takes, without the pod. Beside that the ``image``, the ``scripts`` by
            their names, ``tree`` with the ``suffix``, the ``root_dn``, the
            ``schemas``, the ``uid_max_length`` and the ``editor_group_dns`` of
            :func:`utils.roles.openldap_ha.render_cn_config`, the ``root_password``
            of the apps, the ``directory`` the cluster holds, the ``sizes``, the
            ``log_level``, the ``answer_seconds`` another instance has, how many
            ``open_files`` the server may have, the ``send_seconds`` after which
            it closes a connection that takes nothing, the ``send_buffer`` in
            bytes that it has for each connection, the ``receive_buffer`` in
            bytes at most, because a side with a large one says late that it
            still takes something, and the ``leave_seconds``
            a writer waits until another instance has its last entry, and an
            instance until its server ends by itself.

    Returns:
        ``base`` and ``waves`` of the engine. Each pod runs OpenLDAP and the
        program that picks the writer by a Lease.
    """
    return engine_manifests(role, _whole(role, settings))


def openldap_held_back(role: str, settings: Mapping[str, Any]) -> list[str]:
    return held_back(role, _whole(role, settings))


def openldap_starts_anew(role: str, settings: Mapping[str, Any]) -> bool:
    return is_outdated_inside(_whole(role, settings))
