"""Filters for the sandbox runtime of a cluster."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.probe import pods
from utils.kubernetes.roles import kubernetes_roles, sandboxed_roles

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def k3s_sandboxed_roles(
    names: Iterable[str], applications: Mapping[str, Any]
) -> list[str]:
    """
    Args:
        names: the roles the inventory gives the servers of the cluster.
        applications: the merged configuration of every role.

    Returns:
        Those that run in the cluster and start pods in the sandbox runtime.
    """
    return sandboxed_roles(kubernetes_roles(names), applications)


def k3s_proof_pod(
    image: str, name: str, server: str, runtime: str, resources: Mapping[str, Any]
) -> dict[str, Any]:
    """
    Args:
        image: an image with a shell.
        name: the name of the pod.
        server: the server it starts on.
        runtime: the RuntimeClass it starts in.
        resources: what it may use, the runtime included.

    Returns:
        A pod with the rights of an app that tells the kernel it finds and ends.
    """
    told = {**pods.container(image, "uname", "-r"), "name": "kernel"}
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name},
        "spec": pods.pod(
            containers=[{**told, "resources": dict(resources)}],
            nodeName=server,
            restartPolicy="Never",
            runtimeClassName=runtime,
        ),
    }


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "k3s_proof_pod": k3s_proof_pod,
            "k3s_sandboxed_roles": k3s_sandboxed_roles,
        }
