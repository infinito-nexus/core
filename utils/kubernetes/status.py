"""What the state of a workload and its pods, as the cluster reports it, means.

Trip-wire: like ``cluster``, it runs on the target as a part of
``ansible.module_utils``, so it reaches its neighbour by a relative import only.
"""

from __future__ import annotations

from typing import Any

from .cluster import ClusterError

STUCK = frozenset(
    {
        "CrashLoopBackOff",
        "CreateContainerConfigError",
        "CreateContainerError",
        "ErrImageNeverPull",
        "ErrImagePull",
        "ImagePullBackOff",
        "InvalidImageName",
        "RunContainerError",
    }
)
REVISIONS = ("pod-template-hash", "controller-revision-hash")


def label(item: dict[str, Any]) -> str:
    return f"{item['kind']}/{item['metadata']['name']}"


def reached(item: dict[str, Any]) -> dict[str, str]:
    """
    Args:
        item: an object as the cluster reports it.

    Returns:
        The message of each condition that holds, by its type.
    """
    return {
        condition["type"]: condition.get("message", "")
        for condition in (item.get("status") or {}).get("conditions") or []
        if condition["status"] == "True"
    }


def is_running(item: dict[str, Any]) -> bool:
    """
    Args:
        item: a workload as the cluster reports it.

    Returns:
        Whether a Job is complete or parked, a DaemonSet runs its current
        template on every server it is meant for, or every replica of another
        workload does.

    Raises:
        ClusterError: a Job used up its attempts.
    """
    status = item.get("status") or {}
    if item["kind"] == "Job":
        held = reached(item)
        if "Failed" in held:
            raise ClusterError(f"{label(item)} failed: {held['Failed']}")
        return "Complete" in held or item["spec"].get("suspend", False)
    if item["kind"] == "DaemonSet":
        wanted = status.get("desiredNumberScheduled") or 1
        fields = ("updatedNumberScheduled", "numberAvailable")
    else:
        wanted = item["spec"]["replicas"]
        fields = ("replicas", "updatedReplicas", "availableReplicas")
    return status.get("observedGeneration", 0) >= item["metadata"][
        "generation"
    ] and all(status.get(field, 0) == wanted for field in fields)


def current(pods: list[dict[str, Any]], mark: Any) -> list[dict[str, Any]]:
    """
    Args:
        pods: the pods of the role as the cluster reports them.
        mark: the labels the template of one workload gives its pods.

    Returns:
        The pods of that workload that share the template of the newest one,
        without those an update has yet to replace.
    """

    def revision(pod: dict[str, Any]) -> list[str | None]:
        return [pod["metadata"]["labels"].get(name) for name in REVISIONS]

    own = sorted(
        (pod for pod in pods if mark <= pod["metadata"]["labels"].items()),
        key=lambda pod: pod["metadata"]["creationTimestamp"],
    )
    return [pod for pod in own if revision(pod) == revision(own[-1])]


def troubles(pods: list[dict[str, Any]]) -> list[tuple[str, bool]]:
    """
    Args:
        pods: the pods of the role as the cluster reports them.

    Returns:
        ``(line, stuck)`` per container that does not run and per pod without a
        server: the reason in words, and whether waiting alone does not help.
    """
    found = []
    for pod in pods:
        name, status = pod["metadata"]["name"], pod.get("status") or {}
        found.extend(
            (f"{name}: {condition.get('message', condition.get('reason'))}", False)
            for condition in status.get("conditions") or []
            if condition["type"] == "PodScheduled" and condition["status"] == "False"
        )
        for container in [
            *(status.get("initContainerStatuses") or []),
            *(status.get("containerStatuses") or []),
        ]:
            waiting = (container.get("state") or {}).get("waiting")
            if waiting:
                ended = (container.get("lastState") or {}).get("terminated") or {}
                line = f"{name}: {waiting.get('reason')}: {waiting.get('message', '')}"
                if "exitCode" in ended:
                    line += f" (last exit code {ended['exitCode']})"
                if ended.get("message"):
                    line += f": {ended['message'].strip()}"
                found.append((line, waiting.get("reason") in STUCK))
    return found
