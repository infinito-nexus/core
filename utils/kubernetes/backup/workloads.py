from __future__ import annotations

import json
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.cluster import FORBIDDEN
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.cluster import RESTORE_MARK

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from utils.kubernetes.backup.cluster import Cluster

BACKUP_MARK = "infinito.nexus/stopped-by-backup"


def name_of(item: dict[str, Any]) -> str:
    return item["metadata"]["name"]


def mark_of(workload: dict[str, Any], mark: str) -> str | None:
    """
    Args:
        workload: a Deployment as the cluster lists it.
        mark: ``BACKUP_MARK`` or ``RESTORE_MARK``.

    Returns:
        The number of pods it had before it was stopped, ``None`` without the
        mark.
    """
    return (workload["metadata"].get("annotations") or {}).get(mark)


def claims_of(spec: dict[str, Any]) -> dict[str, str]:
    """
    Args:
        spec: the spec of a pod.

    Returns:
        The name of its volume by the claim behind it.
    """
    return {
        volume["persistentVolumeClaim"]["claimName"]: volume["name"]
        for volume in spec.get("volumes") or []
        if "persistentVolumeClaim" in volume
    }


def mounting(
    workloads: Iterable[dict[str, Any]], claim: str
) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """
    Args:
        workloads: Deployments as the cluster lists them.
        claim: the name of a claim.

    Yields:
        Each Deployment that mounts it, with the container that does.
    """
    for workload in workloads:
        spec = workload["spec"]["template"]["spec"]
        volume = claims_of(spec).get(claim)
        for container in spec["containers"] if volume else ():
            if any(
                mount["name"] == volume for mount in container.get("volumeMounts") or []
            ):
                yield workload, container


def writes(workload: dict[str, Any], container: dict[str, Any], claim: str) -> bool:
    """
    Args:
        workload: a Deployment that mounts the claim.
        container: the container of it that does.
        claim: the name of the claim.

    Returns:
        Whether the container may change the volume.
    """
    volume = claims_of(workload["spec"]["template"]["spec"])[claim]
    return any(
        mount["name"] == volume and not mount.get("readOnly")
        for mount in container["volumeMounts"]
    )


def _patch(
    cluster: Cluster, namespace: str, name: str, replicas: int, marks: dict[str, Any]
) -> None:
    document = {"metadata": {"annotations": marks}, "spec": {"replicas": replicas}}
    cluster.run(
        [
            "patch",
            f"deployment/{name}",
            "--namespace",
            namespace,
            "--type=merge",
            "--patch",
            json.dumps(document),
        ]
    )


def stop(
    cluster: Cluster,
    namespace: str,
    workloads: Iterable[dict[str, Any]],
    mark: str,
    seconds: int,
) -> None:
    """
    Args:
        cluster: the cluster.
        namespace: the namespace of the app.
        workloads: the Deployments to stop.
        mark: what they carry until they are started again.
        seconds: how long their pods may take to end.

    Raises:
        BackupError: a pod is still there when the time is over, or the account
            may end before the workloads are started again. Then nothing is
            stopped.
    """
    cluster.check_account(seconds)
    stopped = []
    for workload in workloads:
        before = next(
            (
                found
                for found in (
                    mark_of(workload, RESTORE_MARK),
                    mark_of(workload, BACKUP_MARK),
                )
                if found is not None
            ),
            workload["spec"]["replicas"],
        )
        marks = {RESTORE_MARK: None, BACKUP_MARK: None, mark: str(before)}
        _patch(cluster, namespace, name_of(workload), 0, marks)
        stopped.append(workload)

    def left() -> list[str]:
        return [
            name_of(pod)
            for workload in stopped
            for pod in cluster.pods_of(namespace, workload)
        ]

    cluster.wait(
        seconds, lambda: not left(), lambda: f"{', '.join(left())} did not end"
    )


def start(cluster: Cluster, namespace: str, mark: str, seconds: int) -> list[str]:
    """
    Args:
        cluster: the cluster.
        namespace: the namespace of the app.
        mark: what the stopped Deployments carry.
        seconds: how long a refused call is repeated, unless the account has no
            right to it, and then how long each may take until it is ready.

    Returns:
        The Deployments that carried the mark. All of them are started before
        the first one is waited for.

    Raises:
        BackupError: one of them did not start or is not ready in time.
    """
    carried: set[str] = set()
    problems: list[str] = []

    def is_started() -> bool:
        problems.clear()
        try:
            marked = {
                name_of(workload): mark_of(workload, mark)
                for workload in cluster.listed(namespace, "deployments")
                if mark_of(workload, mark) is not None
            }
        except BackupError as exc:
            problems.append(f"what was stopped may stay stopped: {exc}")
            return FORBIDDEN in str(exc)
        carried.update(marked)
        for name, before in marked.items():
            try:
                _patch(cluster, namespace, name, int(before), {mark: None})
            except BackupError as exc:
                problems.append(f"{name} stays stopped: {exc}")
        return all(FORBIDDEN in problem for problem in problems)

    with suppress(BackupError):
        cluster.wait(seconds, is_started, lambda: "; ".join(problems))
    for name in sorted(carried):
        try:
            await_ready(cluster, namespace, name, seconds)
        except BackupError as exc:
            problems.append(f"{name} is not ready again: {exc}")
    if problems:
        raise BackupError("; ".join(problems))
    return sorted(carried)


def await_ready(cluster: Cluster, namespace: str, name: str, seconds: int) -> None:
    cluster.run_longer(
        seconds,
        [
            "rollout",
            "status",
            f"deployment/{name}",
            "--namespace",
            namespace,
            f"--timeout={seconds}s",
        ],
    )
