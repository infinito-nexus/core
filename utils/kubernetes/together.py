from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.errors import unsupported

if TYPE_CHECKING:
    from collections.abc import Mapping


def on_one_server(labels: Mapping[str, str]) -> dict[str, Any]:
    """
    Args:
        labels: the labels of the pods to look for.

    Returns:
        The rule that compares servers by these pods: as an affinity the pod
        starts beside them, as an anti-affinity on a server without them.
    """
    return {
        "requiredDuringSchedulingIgnoredDuringExecution": [
            {
                "topologyKey": "kubernetes.io/hostname",
                "labelSelector": {"matchLabels": dict(labels)},
            }
        ]
    }


def check_owner(
    role: str, volume: str, claim: str, pods: Mapping[str, Mapping[str, Any]]
) -> None:
    """
    Args:
        role: the role.
        volume: a volume that several services mount.
        claim: its claim.
        pods: the pod of every service of the role.

    Raises:
        RenderError: two services write to the volume as different users, or
            the pod of a service hands the volume to another group. A pod does
            that at its start even when it only reads.
    """
    writes: dict[str, bool] = {}
    for name, pod in pods.items():
        for mount in pod["containers"][0].get("volumeMounts", ()):
            if mount["name"] == claim:
                writes[name] = writes.get(name, False) or not mount["readOnly"]
    owner = next((name for name, own in writes.items() if own), next(iter(writes)))
    user = pods[owner]["containers"][0]["securityContext"]["runAsUser"]
    group = pods[owner]["securityContext"].get("fsGroup")
    for name, own in writes.items():
        mine = pods[name]["containers"][0]["securityContext"]["runAsUser"]
        if own and mine != user:
            raise unsupported(
                role,
                name,
                "volumes",
                f"volume {volume!r} belongs to user {user} of {owner!r}, and user "
                f"{mine} writes to it too",
            )
        handed = pods[name]["securityContext"].get("fsGroup")
        if handed not in (None, group):
            raise unsupported(
                role,
                name,
                "volumes",
                f"the pod hands volume {volume!r} to group {handed}, and {owner!r} "
                f"needs it with group {group}",
            )
