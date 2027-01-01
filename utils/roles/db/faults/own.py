from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import SERVICE_LABEL
from utils.roles.db.faults.cluster import Cluster, RoundError

if TYPE_CHECKING:
    from collections.abc import Mapping


def _question(pod: Mapping[str, Any]) -> tuple[str, list[str]]:
    """
    Returns:
        The container of a pod that tells whether it is ready, and the command
        for that. One that is asked over the network only has to run.
    """
    for container in pod["spec"]["containers"]:
        if "readinessProbe" in container:
            probe = container["readinessProbe"].get("exec") or {}
            return container["name"], probe.get("command") or ["true"]
    raise RoundError(f"{pod['metadata']['name']} never says that it is ready")


class OwnCluster(Cluster):
    """An engine whose instances the project runs without an operator."""

    LABEL = SERVICE_LABEL

    def state(self) -> dict[str, Any]:
        return self.own("statefulset", self.name)

    def image(self, service: Mapping[str, Any]) -> str:
        (image,) = (
            container["image"]
            for container in self.state()["spec"]["template"]["spec"]["containers"]
            if container["name"] == self.engine
        )
        return image

    def instances(self, *marks: str) -> dict[str, str]:
        """
        Args:
            marks: more labels the pods carry, each with its value.

        Returns:
            The server of each instance that does not end, by the pod.
        """
        chosen = ",".join([f"{SERVICE_LABEL}={self.name}", *marks])
        return {
            pod["metadata"]["name"]: pod["spec"].get("nodeName", "")
            for pod in self.own("pod", f"--selector={chosen}")["items"]
            if "deletionTimestamp" not in pod["metadata"]
        }

    def replicas(self) -> dict[str, str]:
        writer, _node = self.writer()
        return {pod: node for pod, node in self.instances().items() if pod != writer}

    def secret(self, volume: str) -> dict[str, str]:
        """
        Args:
            volume: the volume of an instance that holds a Secret.

        Returns:
            The text of each of its files.
        """
        volumes = self.state()["spec"]["template"]["spec"]["volumes"]
        (name,) = (
            item["secret"]["secretName"] for item in volumes if item["name"] == volume
        )
        return {
            file: base64.b64decode(text).decode()
            for file, text in self.own("secret", name)["data"].items()
        }

    def direct(self, port: int) -> tuple[str, int]:
        pod, _node = self.writer()
        first, *_ = self.own("service", pod)["spec"]["ports"]
        return pod, first["port"]

    def engine_gaps(self) -> list[str]:
        state = self.state()
        status, wanted = state["status"], state["spec"]["replicas"]
        ready = min(status.get(f"{word}Replicas", 0) for word in ("ready", "updated"))
        if (
            ready != wanted
            or status["observedGeneration"] != (state["metadata"]["generation"])
        ):
            return [f"{ready} of {wanted} instances"]
        return []

    def gaps(self) -> list[str]:
        """
        Returns:
            What keeps the cluster from its full strength. A server that has just
            come back shows its pods as they were before it was lost. So once the
            numbers are right, each pod is asked itself.
        """
        found = super().gaps()
        if found:
            return found
        for pod in self.own("pod", f"--selector={SERVICE_LABEL}")["items"]:
            name = pod["metadata"]["name"]
            container, command = _question(pod)
            try:
                self.run_in([name, f"--container={container}"], *command)
            except RoundError:
                found.append(f"{name} is not ready")
        return found

    def move_writer(self, pod: str) -> None:
        """
        Args:
            pod: the pod of the writer. It ends as a server that is emptied ends
                it, and hands the writes over before.
        """
        space = f"--namespace={self.namespace}"
        self.call("delete", "pod", pod, space, "--wait=false")
