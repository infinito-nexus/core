"""The central OpenLDAP, which is brought back as a whole beside the old one."""

from __future__ import annotations

import json
import secrets
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.cluster import SHELL, Pod
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.backup.workloads import name_of

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from utils.kubernetes.backup.cluster import Cluster

ENGINE = "openldap"
WHOLE = "directory"
HELD = "GENERATION"
END = b"end\n"


def _stateful_set(cluster: Cluster, role: str, name: str) -> dict[str, Any]:
    for item in cluster.listed(role, "statefulsets"):
        if name_of(item) == name:
            return item
    raise BackupError(f"{role} has no {name}; deploy it")


def _instances(role: str, item: dict[str, Any]) -> list[Pod]:
    return [
        Pod(role, f"{name_of(item)}-{number}", ENGINE, SHELL)
        for number in range(item["spec"]["replicas"])
    ]


def _held(cluster: Cluster, instances: Iterable[Pod]) -> dict[str, list[str] | None]:
    """
    Returns:
        The directories each instance holds complete, None for one that does
        not answer now.
    """
    found: dict[str, list[str] | None] = {}
    for pod in instances:
        said: list[bytes] = []
        try:
            seconds = cluster.answer_seconds
            cluster.pull(pod, "ask/openldap.sh", sink=said.append, seconds=seconds)
        except BackupError:
            said.clear()
        whole = b"".join(said)
        names = whole.decode().split()[:-1]
        found[pod.name] = names if whole.endswith(END) else None
    return found


def _silent(held: Mapping[str, list[str] | None]) -> list[str]:
    return [name for name, names in held.items() if names is None]


def places_of(cluster: Cluster, role: str, name: str, seconds: int) -> list[str]:
    """
    Args:
        cluster: the cluster.
        role: the role id of the engine, which is also its namespace.
        name: the name of its cluster of instances.
        seconds: how long it may take until all of them answer.

    Returns:
        The one directory, also when no instance holds it any more: a restore is
        the way out of that.

    Raises:
        BackupError: an instance does not answer. It could not follow the others
            to the new directory.
    """
    missing: list[str] = []

    def look() -> list[str]:
        item = _stateful_set(cluster, role, name)
        instances = _instances(role, item)
        missing[:] = _silent(_held(cluster, instances)) if instances else [name]
        return [] if missing else [WHOLE]

    return cluster.wait(
        seconds, look, lambda: f"no answer of {', '.join(missing)} in {role}"
    )


def _place(item: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """
    Returns:
        Where the StatefulSet names the directory its instances hold, as a path
        of a JSON patch, and what stands there.
    """
    containers = item["spec"]["template"]["spec"]["containers"]
    for number, container in enumerate(containers):
        for entry, variable in enumerate(container.get("env") or ()):
            if container["name"] == ENGINE and variable["name"] == HELD:
                path = f"/spec/template/spec/containers/{number}/env/{entry}"
                return path, variable
    raise BackupError(f"{name_of(item)} names no directory")


def _is_open(item: dict[str, Any], fresh: str) -> bool:
    """
    Returns:
        Whether every instance runs with the newest settings and is ready.

    Raises:
        BackupError: the StatefulSet names another directory than the fresh one.
    """
    if _place(item)[1].get("value") != fresh:
        raise BackupError(
            f"{name_of(item)} got another directory while the restored one opened, "
            "for example from a deploy. Restore again when nothing else runs"
        )
    status, wanted = item.get("status") or {}, item["spec"]["replicas"]
    return (
        status.get("observedGeneration") == item["metadata"]["generation"]
        and status.get("updatedReplicas") == wanted
        and status.get("readyReplicas") == wanted
    )


def restore(
    cluster: Cluster, role: str, name: str, digest: str, entries: Iterable[bytes]
) -> None:
    """
    Args:
        cluster: the cluster.
        role: the role id of the engine.
        name: the name of its cluster of instances.
        digest: the checksum of the entries.
        entries: the whole directory as LDIF.

    Raises:
        BackupError: the last instance refused the entries or did not keep all of
            them, or an instance does not answer or the directory was replaced
            meanwhile. The old directory serves on as if nothing had happened.
            When the time is over after the one change that names the new
            directory, the cluster goes on without this program.
    """
    item = _stateful_set(cluster, role, name)
    path, old = _place(item)
    instances = _instances(role, item)
    fresh = secrets.token_hex(8)
    cluster.push(
        instances[-1], "replay/central/openldap.sh", digest, fresh, source=entries
    )
    held = _held(cluster, instances)
    silent = _silent(held)
    if silent:
        raise BackupError(
            f"no answer of {', '.join(silent)} in {role}, so the old directory stays"
        )
    if fresh not in (held[instances[-1].name] or ()):
        raise BackupError(
            f"{instances[-1].name} does not hold the restored directory any more, "
            "so the old one stays"
        )
    change = [
        {"op": "test", "path": path, "value": old},
        {"op": "replace", "path": path, "value": {"name": HELD, "value": fresh}},
    ]
    patch = ["--type=json", f"--patch={json.dumps(change)}"]
    cluster.run(["patch", "statefulset", name, f"--namespace={role}", *patch])
    cluster.wait(
        cluster.copy_seconds,
        lambda: _is_open(_stateful_set(cluster, role, name), fresh),
        lambda: (
            f"not every instance of {role} has opened the new directory yet, "
            "and the cluster goes on with it"
        ),
    )
