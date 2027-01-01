"""What the state of a workload and its pods, as the cluster reports it, means.

Trip-wire: like ``cluster``, it runs on the target as a part of
``ansible.module_utils``, so it reaches its neighbour by a relative import only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .cluster import ClusterError

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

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
ENGINE_LABEL = "cnpg.io/cluster"
INSTANCE_LABEL = "cnpg.io/podRole"
WRITER_MARK = {"infinito.nexus/engine-role": "writer"}
INSTANCE = "instance"
SIGN_IN_SUFFIX = "-sign-in"
HEALTHY = "Cluster in healthy state"
INCOMPLETE = "Waiting for the instances to become active"
NOWHERE = ""
RESTARTED = "kubectl.kubernetes.io/restartedAt"
SETTINGS = ("Database", "DatabaseRole")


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


def is_seen(item: dict[str, Any]) -> bool:
    """
    Args:
        item: an object as the cluster reports it.

    Returns:
        Whether its status speaks about its newest settings.
    """
    seen = (item.get("status") or {}).get("observedGeneration", 0)
    return seen >= item["metadata"]["generation"]


def pod_labels(item: dict[str, Any]) -> dict[str, str]:
    """
    Args:
        item: an object of a manifest.

    Returns:
        The labels of the pods it starts, none when it starts no pod.
    """
    if item["kind"] == "Cluster":
        return {ENGINE_LABEL: item["metadata"]["name"]}
    template = (item.get("spec") or {}).get("template") or {}
    return (template.get("metadata") or {}).get("labels") or {}


def explained(items: list[dict[str, Any]]) -> list[tuple[str, bool]]:
    """
    Args:
        items: the objects that do not run yet.

    Returns:
        ``(line, stuck)`` per database cluster, login and database that says why:
        the reason in words, and whether waiting alone does not help.
    """
    found = []
    for item in items:
        status = item.get("status") or {}
        if item["kind"] == "Cluster" and status.get("phase"):
            words = [status["phase"], status.get("phaseReason")]
            found.append((f"{label(item)}: {': '.join(filter(None, words))}", False))
        elif item["kind"] in SETTINGS and status.get("message"):
            refused = status.get("applied") is False and is_seen(item)
            found.append((f"{label(item)}: {status['message']}", refused))
    return found


def instances_on(
    item: dict[str, Any], pods: Iterable[dict[str, Any]], lost: Collection[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Args:
        item: a database cluster as the cluster reports it.
        pods: the pods of its namespace.
        lost: the names of the servers that do not answer, and ``NOWHERE``
            when the cluster has too few of them.

    Returns:
        The pods of its instances on the other servers, and those on the
        lost ones or on none, which nobody can start anew or end.
    """
    extra = {INSTANCE_LABEL: INSTANCE} if item["kind"] == "Cluster" else {}
    mark = {**pod_labels(item), **extra}
    here: list[dict[str, Any]] = []
    away: list[dict[str, Any]] = []
    for pod in pods:
        labels = labels_on(pod)
        if all(labels.get(key) == value for key, value in mark.items()):
            gone = (pod.get("spec") or {}).get("nodeName", NOWHERE) in lost
            (away if gone else here).append(pod)
    return here, away


def has_instances(
    item: dict[str, Any], pods: Iterable[dict[str, Any]], lost: Collection[str]
) -> bool:
    """
    Args:
        item: a database cluster as the cluster reports it.
        pods: the pods of its namespace.
        lost: the names of the servers that do not answer.

    Returns:
        Whether every instance runs with the newest settings. One on a lost
        server may be missing as long as a majority runs and the writer is
        among it: the apps can write then, and waiting does not bring it back.
    """
    status, wanted = item.get("status") or {}, item["spec"]["instances"]
    _here, away = instances_on(item, pods, lost)
    spared = min(len(away), (wanted - 1) // 2)
    seen = any(
        entry["type"] == "Ready"
        and (entry["status"] == "True" or spared)
        and entry.get("observedGeneration") == item["metadata"]["generation"]
        for entry in status.get("conditions") or ()
    )
    lost_writer = status.get("currentPrimary") in {
        pod["metadata"]["name"] for pod in away
    }
    return (
        seen
        and not lost_writer
        and status.get("phase") in ((HEALTHY, INCOMPLETE) if spared else (HEALTHY,))
        and wanted - spared <= status.get("readyInstances", 0) <= wanted
    )


def has_majority(
    item: dict[str, Any], pods: Iterable[dict[str, Any]], lost: Collection[str]
) -> bool:
    """
    Args:
        item: a StatefulSet as the cluster reports it.
        pods: the pods of its namespace.
        lost: the names of the servers that do not answer.

    Returns:
        Whether every replica on another server is ready with the newest
        template, and whether they are a majority. The one on a lost server, or
        the one that finds no server because its volume is there, is missing
        until the server is back.
    """
    wanted = item["spec"]["replicas"]
    newest = (item.get("status") or {}).get("updateRevision")
    here, away = instances_on(item, pods, {*lost, NOWHERE})
    spared = min(len(away), (wanted - 1) // 2)
    ready = [
        pod
        for pod in here
        if "Ready" in reached({**pod, "kind": "Pod"})
        and labels_on(pod).get(REVISIONS[1]) == newest
    ]
    return is_seen(item) and len(ready) == len(here) and wanted - spared <= len(ready)


def is_running(
    item: dict[str, Any],
    pods: Iterable[dict[str, Any]] = (),
    lost: Collection[str] = (),
) -> bool:
    """
    Args:
        item: a workload as the cluster reports it.
        pods: the pods of its namespace, which only a database cluster needs.
        lost: the names of the servers that do not answer.

    Returns:
        Whether a Job is complete or parked, a DaemonSet runs its current
        template on every server it is meant for, or every replica of another
        workload does. While a server is lost, a StatefulSet needs what
        :func:`has_majority` says. A kind of an add-on is ready once the cluster
        knows it, a database cluster as :func:`has_instances` says, and a login
        or a database once the engine took over its newest settings.

    Raises:
        ClusterError: a Job used up its attempts.
    """
    status = item.get("status") or {}
    if item["kind"] == "CustomResourceDefinition":
        return "Established" in reached(item)
    if item["kind"] == "Cluster":
        return has_instances(item, pods, lost)
    if item["kind"] == "StatefulSet" and lost:
        return has_majority(item, pods, lost)
    if item["kind"] in SETTINGS:
        return status.get("applied") is True and is_seen(item)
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
    return is_seen(item) and all(status.get(field, 0) == wanted for field in fields)


def labels_on(pod: dict[str, Any]) -> dict[str, str]:
    return pod["metadata"].get("labels") or {}


def is_renewed(
    item: dict[str, Any],
    pods: Iterable[dict[str, Any]],
    lost: Collection[str] = (),
) -> bool:
    """
    Args:
        item: a workload as the cluster reports it.
        pods: the pods of its namespace.
        lost: the names of the servers that do not answer.

    Returns:
        Whether every instance of a database cluster made the restart that the
        cluster asks for. Until the operator begins with it, the cluster still
        reports that all is well. An instance on a lost server makes it once
        the server is back.
    """
    asked = (item["metadata"].get("annotations") or {}).get(RESTARTED)
    if item["kind"] != "Cluster" or not asked:
        return True
    here, _away = instances_on(item, pods, lost)
    return all(
        (pod["metadata"].get("annotations") or {}).get(RESTARTED) == asked
        for pod in here
    )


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
        return [labels_on(pod).get(name) for name in REVISIONS]

    own = sorted(
        (pod for pod in pods if mark <= labels_on(pod).items()),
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
