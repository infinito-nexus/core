"""Judge how far a DaemonSet has rolled out the Secrets of a volume."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable


def secrets_of(volume: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Args:
        volume: a volume of a pod.

    Returns:
        The Secrets it projects, each with its name and files.
    """
    sources = (volume.get("projected") or {}).get("sources") or []
    return [source["secret"] for source in sources]


def volume_in(pod: dict[str, Any], name: str) -> dict[str, Any]:
    """
    Args:
        pod: the ``spec`` of a pod.
        name: the name of a volume.

    Returns:
        The volume, empty when the pod has none of that name.
    """
    return next((item for item in pod.get("volumes") or [] if item["name"] == name), {})


def condition(pod: dict[str, Any], kind: str) -> dict[str, Any]:
    reported = (pod.get("status") or {}).get("conditions") or []
    return next((item for item in reported if item["type"] == kind), {})


def holds(pod: dict[str, Any], kind: str) -> bool:
    return condition(pod, kind).get("status") == "True"


def stays(pod: dict[str, Any]) -> bool:
    return "deletionTimestamp" not in pod["metadata"]


def server_of(pod: dict[str, Any]) -> str:
    """
    Args:
        pod: a pod of a DaemonSet as the cluster reports it.

    Returns:
        The server it runs on, or the one it is made for while it has none.
    """
    spec = pod["spec"]
    if spec.get("nodeName"):
        return spec["nodeName"]
    asked = spec["affinity"]["nodeAffinity"]
    terms = asked["requiredDuringSchedulingIgnoredDuringExecution"]["nodeSelectorTerms"]
    return terms[0]["matchFields"][0]["values"][0]


def stopped_by(container: dict[str, Any]) -> str:
    """
    Args:
        container: the status of a container of a pod.

    Returns:
        Why it does not run, or how it ended the last time when it failed; empty
        for one that did neither.
    """
    state = container.get("state") or {}
    if state.get("waiting"):
        return str(state["waiting"].get("reason"))
    before = container.get("lastState") or {}
    ended = state.get("terminated") or before.get("terminated") or {}
    return (
        f"it ended with exit code {ended['exitCode']}" if ended.get("exitCode") else ""
    )


def trouble(pods: list[dict[str, Any]]) -> str:
    """
    Args:
        pods: the new pods of one server that are not ready.

    Returns:
        What the server waits for, in words.
    """
    for pod in pods:
        placed = condition(pod, "PodScheduled")
        if placed.get("status") == "False":
            return f"no room for the new pod: {placed.get('message')}"
        status = pod.get("status") or {}
        for container in [
            *(status.get("initContainerStatuses") or []),
            *(status.get("containerStatuses") or []),
        ]:
            reason = stopped_by(container)
            if reason:
                return f"the new pod does not start: {reason}"
    return "the new pod is not ready" if pods else "there is no new pod yet"


def mounts(pod: dict[str, Any], volume: dict[str, Any]) -> bool:
    """
    Args:
        pod: the ``spec`` of a pod.
        volume: a volume with projected Secrets.

    Returns:
        Whether the pod mounts these Secrets under the name of the volume.
    """
    return secrets_of(volume_in(pod, volume["name"])) == secrets_of(volume)


def is_over(workload: dict[str, Any]) -> bool:
    """
    Args:
        workload: a DaemonSet as the cluster reports it.

    Returns:
        Whether each server the DaemonSet counts has a ready pod of the newest
        kind and no older one. It does not count a server that is silent,
        however that server went down.
    """
    status = workload["status"]
    done = min(
        status.get("updatedNumberScheduled", 0), status.get("numberAvailable", 0)
    )
    return (
        status.get("observedGeneration") == workload["metadata"]["generation"]
        and done >= status["desiredNumberScheduled"] > 0
    )


class Progress(NamedTuple):
    """How far a rollout is.

    Attributes:
        missing: what it still waits for, empty when it is over.
        servers: every server with a pod.
        lost: those of them it passed over, known once it is over.
    """

    missing: str
    servers: tuple[str, ...] = ()
    lost: tuple[str, ...] = ()


def judge(
    workload: dict[str, Any], pods: Iterable[dict[str, Any]], volume: dict[str, Any]
) -> Progress:
    """
    Args:
        workload: a DaemonSet as the cluster reports it.
        pods: its pods.
        volume: the volume every server is to mount.

    Returns:
        How far the rollout of that volume is.
    """
    by_server: dict[str, list[dict[str, Any]]] = {}
    for pod in pods:
        by_server.setdefault(server_of(pod), []).append(pod)
    behind = {}
    for server, own in sorted(by_server.items()):
        new = [pod for pod in own if stays(pod) and mounts(pod["spec"], volume)]
        if not any(holds(pod, "Ready") for pod in new):
            behind[server] = trouble(new)
    if is_over(workload) and mounts(workload["spec"]["template"]["spec"], volume):
        return Progress("", tuple(sorted(by_server)), tuple(behind))
    if not workload["status"]["desiredNumberScheduled"]:
        return Progress("no server with a pod of the proxy answers")
    reasons = "; ".join(f"{server}: {reason}" for server, reason in behind.items())
    return Progress(reasons or "the cluster has not finished the rollout")
