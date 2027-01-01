from __future__ import annotations

import json
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.cluster import Pod, selector_of
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.backup.workloads import mounting, name_of, writes
from utils.kubernetes.model import MANAGED_LABEL, MANAGER, ROLE_LABEL, SERVICE_LABEL
from utils.kubernetes.probe.pods import NOBODY, hindrance, ready_address

if TYPE_CHECKING:
    from collections.abc import Iterator

    from utils.kubernetes.backup.cluster import Cluster
    from utils.kubernetes.backup.settings import Settings

FOLDER = "/volume"
HELPER = "infinito-backup"
SHELL = "sh"
_ACCOUNT = ("runAsUser", "runAsGroup")
_GROUPS = ("fsGroup", "fsGroupChangePolicy", "supplementalGroups")


def labels_of(role: str) -> dict[str, str]:
    """
    Args:
        role: the role id.

    Returns:
        The labels of the Jobs and pods that read or write its volumes. They
        name the role, so the next deploy removes a Job that was left behind.
    """
    return {ROLE_LABEL: role, SERVICE_LABEL: HELPER, MANAGED_LABEL: MANAGER}


@dataclass(frozen=True)
class Volume:
    """
    Attributes:
        role: the role id, which is also the namespace.
        claim: the name of the claim.
        workloads: the Deployments of the role.
    """

    role: str
    claim: str
    workloads: list[dict[str, Any]]

    def users(self) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """
        Returns:
            The Deployments that mount it, each with the container that does.
            Those that write to it come first, because its files belong to
            their user.
        """
        return sorted(
            mounting(self.workloads, self.claim),
            key=lambda found: not writes(*found, self.claim),
        )


def _security(outer: dict[str, Any], inner: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        outer: the security context of the pod that mounts the volume.
        inner: the one of the container that does.

    Returns:
        The security context of a pod with the same user and groups, or with
        nobody when they name no user.
    """
    account = {
        "runAsUser": NOBODY,
        "runAsGroup": NOBODY,
        **{key: outer[key] for key in _ACCOUNT if key in outer},
        **{key: inner[key] for key in _ACCOUNT if key in inner},
    }
    return {
        "runAsNonRoot": account["runAsUser"] != 0,
        "seccompProfile": {"type": "RuntimeDefault"},
        **account,
        **{key: outer[key] for key in _GROUPS if key in outer},
    }


def _container(settings: Settings, *, is_writing: bool) -> dict[str, Any]:
    return {
        "name": HELPER,
        "image": settings.image,
        "command": ["sleep", str(settings.copy_seconds)],
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
        "resources": settings.pod_resources,
        "volumeMounts": [
            {"name": "volume", "mountPath": FOLDER, "readOnly": not is_writing}
        ],
    }


def _on(node: str) -> dict[str, Any]:
    here = {"key": "metadata.name", "operator": "In", "values": [node]}
    required = {"nodeSelectorTerms": [{"matchFields": [here]}]}
    return {
        "nodeAffinity": {"requiredDuringSchedulingIgnoredDuringExecution": required}
    }


def helper_job(
    volume: Volume, settings: Settings, *, node: str, is_writing: bool
) -> dict[str, Any]:
    """
    Args:
        volume: the volume to mount. Without an app that mounts it the pod runs
            as nobody.
        settings: the image and the time it may live.
        node: the server a running app holds the volume on, empty when none
            does.
        is_writing: whether the pod may change the volume.

    Returns:
        The manifest of the Job. Its pod waits, the programs come later.
    """
    template: dict[str, Any] = {}
    inner: dict[str, Any] = {}
    if users := volume.users():
        (app, container), *_ = users
        template = app["spec"]["template"]["spec"]
        inner = container.get("securityContext") or {}
    claimed = {"claimName": volume.claim}
    spec: dict[str, Any] = {
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "terminationGracePeriodSeconds": 0,
        "tolerations": template.get("tolerations") or [],
        "imagePullSecrets": template.get("imagePullSecrets") or [],
        "securityContext": _security(template.get("securityContext") or {}, inner),
        "containers": [_container(settings, is_writing=is_writing)],
        "volumes": [{"name": "volume", "persistentVolumeClaim": claimed}],
    }
    if node:
        spec["affinity"] = _on(node)
    labels = labels_of(volume.role)
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": HELPER, "namespace": volume.role, "labels": labels},
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": settings.copy_seconds,
            "template": {"metadata": {"labels": labels}, "spec": spec},
        },
    }


def sweep(cluster: Cluster, role: str, seconds: int) -> None:
    """
    Args:
        cluster: the cluster.
        role: the role id.
        seconds: how long the pod of a Job may take to end.
    """
    cluster.run_longer(
        seconds,
        [
            "delete",
            "jobs",
            "--namespace",
            role,
            "--selector",
            selector_of(labels_of(role)),
            "--cascade=foreground",
            f"--timeout={seconds}s",
        ],
    )


@contextmanager
def helper(
    cluster: Cluster, volume: Volume, settings: Settings, *, is_writing: bool
) -> Iterator[Pod]:
    """
    Args:
        cluster: the cluster.
        volume: the volume to mount.
        settings: the image and the times.
        is_writing: whether the pod may change the volume.

    Yields:
        The running pod, which mounts the volume at ``FOLDER``. It is gone
        afterwards.

    Raises:
        BackupError: the pod does not start in time.
    """
    role = volume.role
    nodes = (
        pod["spec"].get("nodeName", "")
        for app, _ in volume.users()
        for pod in cluster.pods_of(role, app)
    )
    node = next(filter(None, nodes), "")
    job = helper_job(volume, settings, node=node, is_writing=is_writing)
    sweep(cluster, role, settings.start_seconds)
    cluster.run(["create", "-f", "-"], json.dumps(job))
    try:

        def pods() -> list[dict[str, Any]]:
            return cluster.listed(role, "pods", labels_of(role))

        def ready() -> str:
            found = pods()
            return name_of(found[0]) if ready_address(found) else ""

        name = cluster.wait(
            settings.start_seconds,
            ready,
            lambda: f"no pod mounts the volume: {hindrance(pods())}",
        )
        yield Pod(role, name, HELPER, SHELL)
    except BaseException:
        with suppress(BackupError):
            sweep(cluster, role, settings.start_seconds)
        raise
    sweep(cluster, role, settings.start_seconds)
