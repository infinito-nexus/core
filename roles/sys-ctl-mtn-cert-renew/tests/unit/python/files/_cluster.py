from __future__ import annotations

import json
from typing import Any

TARGET = "daemonset/openresty"
SERVERS = ("node-1", "node-2", "node-3")


class Killed(BaseException):
    pass


class RefusedError(Exception):
    pass


def _volumes(workload: dict[str, Any]) -> list[dict[str, Any]]:
    return workload["spec"]["template"]["spec"]["volumes"]


def retire(pods: list[dict[str, Any]]) -> None:
    for pod in pods:
        pod["metadata"]["deletionTimestamp"] = "2026-12-25T00:00:00Z"


def stays(pod: dict[str, Any]) -> bool:
    return "deletionTimestamp" not in pod["metadata"]


def is_ready(pod: dict[str, Any]) -> bool:
    last = pod["status"]["conditions"][-1]
    return last["type"] == "Ready" and last["status"] == "True"


class Cluster:
    """Answers kubectl like the API server, and rolls the pods like a DaemonSet.

    Args:
        manifests: what the deploy applied.

    Attributes:
        off: the servers that are off.
        noticed: the servers of ``off`` the cluster knows to be lost.
        faults: the ``status`` of a new pod that does not start, by server.
        silent: how many more calls the API refuses.
        refused: the calls the API refuses, as ``(verb, count)``.
        busy: how many more times the DaemonSet changes right after a look.
        kill_on: the call that ends the program, as ``(verb, count)``.
    """

    def __init__(self, manifests: list[dict[str, Any]]) -> None:
        self.off: set[str] = set()
        self.noticed: set[str] = set()
        self.faults: dict[str, dict[str, Any]] = {}
        self.silent = 0
        self.refused: set[tuple[str, int]] = set()
        self.busy = 0
        self.kill_on: tuple[str, int] | None = None
        self.calls: list[list[str]] = []
        self.objects: dict[str, dict[str, Any]] = {}
        for item in manifests:
            self.store(item)
        self.pods = {server: [self.pod(server)] for server in SERVERS}
        self.status: dict[str, int] = {}
        self.report()

    def store(self, item: dict[str, Any]) -> None:
        item = json.loads(json.dumps(item))
        key = f"{item['kind']}/{item['metadata']['name']}".lower()
        held = self.objects.get(key)
        version = item["metadata"].pop("resourceVersion", None)
        generation = 0
        if held:
            old = {**held["metadata"]}
            if version not in (None, old.pop("resourceVersion")):
                raise RefusedError("the object has been modified")
            generation = old.pop("generation")
            if {**held, "metadata": old} == item:
                return
        item["metadata"]["generation"] = generation + 1
        self.objects[key] = item
        self.touch(key, held)

    def touch(self, key: str, held: dict[str, Any] | None) -> None:
        before = int(held["metadata"]["resourceVersion"]) if held else 0
        self.objects[key]["metadata"]["resourceVersion"] = str(before + 1)

    def report(self) -> None:
        """Write the numbers of the DaemonSet, without the servers it lost."""
        workload = self.objects[TARGET]
        oldest = [
            next(iter(own), None)
            for server, own in self.pods.items()
            if server not in self.noticed
        ]
        there = [pod for pod in oldest if pod]
        status = {
            "observedGeneration": workload["metadata"]["generation"],
            "desiredNumberScheduled": len(oldest),
            "numberAvailable": sum(map(is_ready, there)),
            "updatedNumberScheduled": sum(
                pod["spec"]["volumes"] == _volumes(workload) for pod in there
            ),
        }
        if status != self.status:
            self.status = status
            self.touch(TARGET, workload)

    def pod(self, server: str) -> dict[str, Any]:
        fault = self.faults.get(server)
        ready = "False" if fault else "True"
        place = {"nodeName": server}
        if fault and fault["conditions"][0]["status"] == "False":
            terms = [{"matchFields": [{"key": "metadata.name", "values": [server]}]}]
            asked = {"nodeSelectorTerms": terms}
            place = {
                "affinity": {
                    "nodeAffinity": {
                        "requiredDuringSchedulingIgnoredDuringExecution": asked
                    }
                }
            }
        status = {
            "conditions": [
                {"type": "ContainersReady", "status": ready},
                {"type": "Ready", "status": ready},
            ]
        }
        return {
            "metadata": {"name": f"openresty-{server}"},
            "spec": {
                **place,
                "volumes": json.loads(json.dumps(_volumes(self.objects[TARGET]))),
            },
            "status": fault or status,
        }

    def notice(self, server: str, *withdrawn: str) -> None:
        """
        Args:
            server: the server that went down.
            withdrawn: the conditions its pods lose beside ``Ready``. A server
                that is shut down in order still reports the end of its
                containers.
        """
        self.off.add(server)
        self.noticed.add(server)
        for pod in self.pods[server]:
            for item in pod["status"]["conditions"]:
                if item["type"] in ("Ready", *withdrawn):
                    item["status"] = "False"
        self.report()

    def come_back(self, server: str) -> None:
        self.off.discard(server)
        self.noticed.discard(server)
        self.pods[server] = []
        self.report()

    def roll(self) -> None:
        """Do what the cluster does between two looks of the program."""
        asked = _volumes(self.objects[TARGET])
        for server in self.noticed:
            retire(
                [pod for pod in self.pods[server] if pod["spec"]["volumes"] != asked]
            )
        for server in self.pods.keys() - self.off:
            self.pods[server] = [pod for pod in self.pods[server] if stays(pod)]
        for server in sorted(self.pods.keys() - self.noticed):
            if not self.replace(server):
                break
        self.report()

    def replace(self, server: str) -> bool:
        """
        Args:
            server: a server the cluster takes for alive.

        Returns:
            Whether its new pod is ready, so that the next server has its turn.
            An old pod that is not ready is not kept beside a new one.
        """
        asked = _volumes(self.objects[TARGET])
        own = self.pods[server]
        new = [pod for pod in own if pod["spec"]["volumes"] == asked]
        old = [pod for pod in own if pod not in new]
        if not new:
            own.append(self.pod(server))
            if server in self.off:
                own[-1]["status"] = {
                    "conditions": [{"type": "PodScheduled", "status": "True"}]
                }
        elif is_ready(new[0]) or not all(map(is_ready, old)):
            retire(old)
        return bool(new) and is_ready(new[0])

    def serving(self) -> dict[str, list[str]]:
        """
        Returns:
            The Secrets that the ready pods which stay mount, by server.
        """
        return {
            server: [
                source["secret"]["name"]
                for pod in own
                if stays(pod) and is_ready(pod)
                for volume in pod["spec"]["volumes"]
                for source in volume.get("projected", {}).get("sources", [])
            ]
            for server, own in self.pods.items()
        }

    def secrets(self) -> set[str]:
        return {name for name in self.objects if name.startswith("secret/")}

    def verbs(self) -> list[str]:
        return [call[0] for call in self.calls]

    def __call__(self, arguments: list[str], data: str | None = None) -> str:
        self.calls.append(arguments)
        verb = arguments[0]
        if self.kill_on == (verb, self.verbs().count(verb)):
            raise Killed
        if self.silent or (verb, self.verbs().count(verb)) in self.refused:
            self.silent = max(0, self.silent - 1)
            raise RefusedError(f"kubectl {verb}: connection refused")
        if verb != "apply" and "--namespace" not in arguments:
            raise RefusedError(f"kubectl {verb}: forbidden outside the namespace")
        if verb == "get":
            answer = json.dumps(self._answer(arguments[1]))
            if self.busy and arguments[1] == TARGET:
                self.busy -= 1
                self.touch(TARGET, self.objects[TARGET])
            return answer
        if verb == "apply":
            for item in json.loads(data)["items"]:
                self.store(item)
        if verb == "delete":
            for name in arguments:
                if name.startswith("secret/"):
                    self.remove(name, "--ignore-not-found" in arguments)
        return ""

    def remove(self, name: str, may_be_gone: bool) -> None:
        if name not in self.objects and not may_be_gone:
            raise RefusedError(f"{name} not found")
        self.objects.pop(name, None)

    def _answer(self, what: str) -> dict[str, Any]:
        if what == "pods":
            items = [pod for own in self.pods.values() for pod in own]
            if "--selector" not in self.calls[-1]:
                items.append({"metadata": {}, "spec": {"nodeName": "stranger"}})
            return {"items": items}
        return {**self.objects[what], "status": self.status}


class Clock:
    """Stands in for the module ``time``; the cluster works while others sleep."""

    def __init__(self, *work: Any) -> None:
        self.now = 0.0
        self.work = work

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        for step in self.work:
            step()
