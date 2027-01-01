from __future__ import annotations

import copy
import sys
import unittest

from tests.utils.agent_broker import BROKER_DIR, declared, programs_of

sys.path.insert(0, str(BROKER_DIR))

import engine
import pods

NAMESPACE = "agents"
RUNTIME = "sandbox"
BROKER_URL = "http://broker:1234"
SETTINGS = {
    **declared()["agents"]["pods"],
    "namespace": NAMESPACE,
    "waiter_image": "busybox:1",
    "pause_seconds": 0,
}
PODS = f"/api/v1/namespaces/{NAMESPACE}/pods"
PLATFORMS = {
    "hermes": {
        "image": "hermes:1",
        "entrypoint": ["/start.sh"],
        "command": ["gateway"],
        "env": {"API_SERVER_PORT": "8642", "PRICE": "$5 $(HOME)"},
        "key_env": "API_SERVER_KEY",
        "config_path": "/opt/data/config.yaml",
        "config_render": {"api_key": "${key}", "base_url": "${relay_url}"},
        "data": "/opt/data",
        "writable": ["/tmp"],
        "storage": 4294967296,
        "user": "10000:10000",
        "cpus": "2.0",
        "mem_limit": "4294967296",
        "mem_reservation": "2147483648",
        "port": "8642",
        "health": "/health",
        "request_model": "hermes-agent",
    }
}


class FakeCluster:
    """
    Args:
        runtime: what a created pod comes back with, None for what it asked for.
        full: how many calls the quota refuses before a pod may come up, None for
            none of them.
        silent: the verbs the API does not answer.

    Attributes:
        lingers: how many lists still show a pod after its deletion.
    """

    def __init__(self, runtime=None, full=None, silent=()):
        self.runtime = runtime
        self.lingers = 0
        self.full = full
        self.silent = silent
        self.pods = {}
        self.calls = []
        self.issued = 0

    def call(self, method, path, body=None, query=None, expect=None):
        self.calls.append((method, path, copy.deepcopy(body)))
        if path != PODS and not path.startswith(f"{PODS}/"):
            raise engine.EngineError(f"{method} {path} is forbidden", 403)
        if method in self.silent:
            raise engine.EngineError(f"{method} {path} failed: timed out")
        name = path.removeprefix(PODS).lstrip("/")
        if method == "POST":
            return self._create(body)
        if method == "DELETE":
            return self._delete(name, body["preconditions"]["uid"])
        return {"items": self._listed(query)}

    def _create(self, body):
        if self.full:
            self.full -= 1
            raise engine.EngineError("exceeded quota: agents, used: pods=2", 403)
        self.issued += 1
        pod = copy.deepcopy(body)
        name = pod["metadata"].pop("generateName") + str(self.issued)
        pod["metadata"]["name"] = name
        pod["metadata"]["uid"] = f"uid-{self.issued}"
        pod["status"] = {
            "phase": "Pending",
            "podIP": f"10.42.0.{self.issued}",
            "startTime": "2020-01-01T00:00:00Z",
        }
        if self.runtime is not None:
            pod["spec"]["runtimeClassName"] = self.runtime
        self.pods[name] = pod
        return copy.deepcopy(pod)

    def _delete(self, name, uid):
        pod = self.pods.get(name)
        if pod is None or pod["metadata"]["uid"] != uid:
            return
        pod["metadata"]["deletionTimestamp"] = "2020-01-01T00:01:00Z"
        pod["lists_left"] = self.lingers

    def _listed(self, query):
        for name, pod in list(self.pods.items()):
            if "lists_left" in pod:
                if not pod["lists_left"]:
                    del self.pods[name]
                pod["lists_left"] -= 1
        label, _, wanted = (query or {}).get("labelSelector", "").partition("=")
        return [
            copy.deepcopy(pod)
            for pod in self.pods.values()
            if not label or pod["metadata"]["labels"].get(label) == wanted
        ]

    def lose(self, agent):
        """
        Args:
            agent: the name of an agent whose server is lost: its pod is marked as
                ending and stays.
        """
        self.lingers = 10**6
        self.pod_of(agent)["metadata"]["deletionTimestamp"] = "2020-01-01T00:01:00Z"

    def pod_of(self, agent):
        """
        Args:
            agent: the name of an agent.

        Returns:
            Its only pod, as the cluster keeps it.
        """
        (pod,) = (
            pod
            for pod in self.pods.values()
            if pod["metadata"]["labels"][pods.LABEL_AGENT] == agent
        )
        return pod


class PodCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(programs_of(pods))
        self.cluster = FakeCluster()

    @staticmethod
    def backend_on(cluster, **changed):
        """
        Args:
            cluster: the :class:`FakeCluster`.
            changed: what differs from the usual settings.
        """
        return pods.PodBackend(
            **{
                "cluster": cluster,
                "settings": SETTINGS,
                "runtime": RUNTIME,
                "handover_url": f"{BROKER_URL}/agent",
                "secret": "secret",
                **changed,
            }
        )


def spec(name="agent-hermes-1", owner="owner"):
    """
    Args:
        name: the name of the agent.
        owner: whom it belongs to.

    Returns:
        What ``pod_agents.PodAgents`` tells the backend about an agent.
    """
    platform = PLATFORMS["hermes"]
    return {
        **{
            key: platform[key]
            for key in (
                "image",
                "entrypoint",
                "command",
                "env",
                "key_env",
                "config_path",
                "data",
                "writable",
                "storage",
                "user",
            )
        },
        "name": name,
        "labels": {engine.LABEL_PLATFORM: "hermes", engine.LABEL_OWNER: owner},
        "nano_cpus": 2_000_000_000,
        "memory": 4294967296,
        "memory_reservation": 2147483648,
    }
