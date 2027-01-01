"""The kubernetes backend: agents as sandboxed pods in a namespace of their own."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import ipaddress
import re
import ssl
import time
from pathlib import Path

from engine import LABEL_OWNER, LABEL_PLATFORM, AgentGoneError, EngineError

from utils.docker import engine as transport

LABEL_AGENT = "infinito.agent.name"
LABEL_ISSUER = "infinito.agent.issuer"
ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
STEPS = Path(__file__).with_name("steps")
NAME = re.compile(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?")
ENDED = ("Failed", "Succeeded")
QUOTA_REFUSAL = "exceeded quota"
HANDOVER_DIR = "/run/agent"
HANDOVER_FILE = f"{HANDOVER_DIR}/handover"
LOCKED = {
    "allowPrivilegeEscalation": False,
    "readOnlyRootFilesystem": True,
    "capabilities": {"drop": ["ALL"]},
}


class Cluster(transport.Engine):
    """
    Args:
        host: address of the API inside the cluster.
        port: its port.
        account: directory the cluster keeps the token and the CA of the pod in.
        timeout: seconds per API call.
    """

    def __init__(self, host, port, account, timeout):
        super().__init__(f"{host}:{port}", timeout)
        self.host = host
        self.port = int(port)
        self.account = Path(account)

    def connection(self, timeout):
        trusted = ssl.create_default_context(cafile=str(self.account / "ca.crt"))
        return http.client.HTTPSConnection(
            self.host, self.port, timeout=timeout, context=trusted
        )

    def headers(self):
        token = (self.account / "token").read_text().strip()
        return {"Authorization": f"Bearer {token}"}


def checked(name):
    """Return ``name`` when it can be the name of a pod and its host name.

    Args:
        name: a name built from a request, or one the cluster answered with.

    Raises:
        EngineError: it is no DNS label.
    """
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise EngineError(f"{name!r} is no name for a pod")
    return name


def argv(*parts):
    """Return a command as the cluster reads it, which replaces ``$(NAME)``.

    Args:
        parts: the program and its arguments.
    """
    return [str(part).replace("$", "$$") for part in parts]


def _step(name, *arguments):
    return argv("sh", "-c", (STEPS / name).read_text(), "sh", *arguments)


def _ended(pod):
    return (pod.get("status") or {}).get("phase") in ENDED


def _label(pod, key):
    return (pod["metadata"].get("labels") or {}).get(key, "")


class PodBackend:
    """
    Args:
        cluster: the :class:`Cluster`.
        settings: ``namespace`` of the agents, ``waiter_image`` with a shell,
            ``nc`` and ``wget`` for the first steps, ``grace``, the seconds an
            agent gets to end, ``gone_seconds``, how much later its pod has to
            be gone, ``recount_seconds``, after which the cluster has counted
            its quota anew, ``pause_seconds`` between two looks,
            ``step_attempts`` and ``step_resources`` of a first step, and
            ``handover_size``, the room for key and config.
        runtime: RuntimeClass every agent must run under (``runsc``).
        handover_url: address of the broker below which an agent fetches its key.
        secret: what the keys of the agents are derived from.
    """

    def __init__(self, cluster, settings, runtime, handover_url, secret):
        self.cluster = cluster
        self.namespace = checked(settings["namespace"])
        self.pods = f"/api/v1/namespaces/{self.namespace}/pods"
        self.runtime = runtime
        self.settings = settings
        self.grace = settings["grace"]
        self.handover_url = handover_url
        self.secret = secret.encode()
        self.issuer = hashlib.sha256(self._derive("issuer").encode()).hexdigest()[:16]

    def _derive(self, text):
        digest = hmac.new(self.secret, f"agent/{text}".encode(), hashlib.sha256)
        return base64.urlsafe_b64encode(digest.digest()).decode().rstrip("=")

    @staticmethod
    def _detail(pod):
        return {"Name": _label(pod, LABEL_AGENT), "pod": pod}

    def _list(self, name=None):
        query = None
        if name is not None:
            query = {"labelSelector": f"{LABEL_AGENT}={checked(name)}"}
        return self.cluster.call("GET", self.pods, query=query)["items"]

    def is_running(self, detail):
        pod = detail["pod"]
        return not _ended(pod) and not pod["metadata"].get("deletionTimestamp")

    def _live(self, pods):
        return [detail for detail in map(self._detail, pods) if self._usable(detail)]

    def _usable(self, detail):
        pod = detail["pod"]
        return bool(
            self.is_running(detail)
            and pod["spec"].get("runtimeClassName") == self.runtime
            and _label(pod, LABEL_ISSUER) == self.issuer
            and _label(pod, LABEL_PLATFORM)
            and NAME.fullmatch(detail["Name"])
        )

    def find(self, name):
        return next(iter(self._live(self._list(name))), None)

    def list_agents(self):
        return self._live(self._list())

    @staticmethod
    def labels_of(detail):
        metadata = detail["pod"]["metadata"]
        return {
            LABEL_PLATFORM: _label(detail["pod"], LABEL_PLATFORM),
            LABEL_OWNER: (metadata.get("annotations") or {}).get(LABEL_OWNER, ""),
        }

    @staticmethod
    def started_at(detail):
        return (detail["pod"].get("status") or {}).get("startTime") or ""

    def key_of(self, detail):
        return self._derive(detail["pod"]["metadata"]["uid"])

    def host_of(self, name):
        """Return the address of the live agent ``name``.

        Args:
            name: agent name.

        Raises:
            AgentGoneError: it has no pod any more.
            EngineError: its pod has no address yet.
        """
        detail = self.find(name)
        if detail is None:
            raise AgentGoneError(f"{name} has no pod")
        address = (detail["pod"].get("status") or {}).get("podIP") or ""
        try:
            return str(ipaddress.IPv4Address(address))
        except ValueError as error:
            raise EngineError(f"{name} has no address yet") from error

    def at(self, name, address):
        """Return the live agent ``name`` when it alone holds ``address``, else None.

        Args:
            name: the agent a caller says it is.
            address: where the call came from.
        """
        holders = [
            pod
            for pod in self._list()
            if (pod.get("status") or {}).get("podIP") == address and not _ended(pod)
        ]
        if len(holders) != 1 or _label(holders[0], LABEL_AGENT) != name:
            return None
        return next(iter(self._live(holders)), None)

    def network_for(self, name, _labels, _container, _alias):
        return name

    def _placed(self, manifest):
        """Create a pod and return it.

        Args:
            manifest: the pod.
        """
        deadline = time.monotonic() + 2 * self.grace + self.settings["recount_seconds"]
        while True:
            try:
                return self.cluster.call("POST", self.pods, body=manifest)
            except EngineError as error:
                if QUOTA_REFUSAL not in str(error) or time.monotonic() >= deadline:
                    raise
            time.sleep(self.settings["pause_seconds"])

    def create(self, spec, _network_id):
        for pod in self._list(spec["name"]):
            self._delete(pod)
        detail = self._detail(self._placed(self.manifest(spec)))
        pod = detail["pod"]
        runtime = pod["spec"].get("runtimeClassName")
        if runtime != self.runtime:
            self.stop(detail)
            raise EngineError(
                f"{detail['Name']} came up under '{runtime}', not '{self.runtime}'; "
                "deleted it rather than run it on the host kernel"
            )
        return detail

    def _delete(self, pod):
        self.cluster.call(
            "DELETE",
            f"{self.pods}/{checked(pod['metadata']['name'])}",
            body={
                "apiVersion": "v1",
                "kind": "DeleteOptions",
                "gracePeriodSeconds": self.grace,
                "preconditions": {"uid": pod["metadata"]["uid"]},
            },
            expect=(200, 202, 404, 409),
        )

    def stop(self, detail):
        """Delete the pod of an agent and wait until it is gone.

        Args:
            detail: what ``find`` or ``list_agents`` returned.
        """
        self.delete(detail)
        self.await_end(detail)

    def delete(self, detail):
        """Tell the cluster to end an agent, and wait for nothing.

        Args:
            detail: what ``find`` or ``list_agents`` returned.
        """
        self._delete(detail["pod"])

    def await_end(self, detail):
        """Wait until the pod of an agent that was deleted is gone.

        Args:
            detail: what ``find`` or ``list_agents`` returned.

        Raises:
            EngineError: it is still there after its grace and ``gone_seconds``.
        """
        uid = detail["pod"]["metadata"]["uid"]
        deadline = time.monotonic() + self.grace + self.settings["gone_seconds"]
        while any(pod["metadata"]["uid"] == uid for pod in self._list(detail["Name"])):
            if time.monotonic() >= deadline:
                raise EngineError(f"{detail['Name']} is still there after its deletion")
            time.sleep(self.settings["pause_seconds"])

    def sweep(self):
        listed = self._list()
        kept = {
            detail["Name"]: detail["pod"]["metadata"]["uid"]
            for detail in reversed(self._live(listed))
        }
        for pod in listed:
            if pod["metadata"]["uid"] != kept.get(_label(pod, LABEL_AGENT)):
                self._delete(pod)

    def _first_steps(self, name):
        """Return the steps before the agent: wait for the network rules, then fetch key and config.

        Args:
            name: the agent.
        """
        attempts = self.settings["step_attempts"]
        shared = {
            "image": self.settings["waiter_image"],
            "resources": self.settings["step_resources"],
            "securityContext": LOCKED,
            "terminationMessagePolicy": "FallbackToLogsOnError",
        }
        return [
            {
                **shared,
                "name": "await-rules",
                "command": _step("await_rules.sh", attempts, "closed"),
            },
            {
                **shared,
                "name": "fetch-key",
                "command": _step(
                    "fetch_key.sh",
                    f"{self.handover_url}/{name}",
                    HANDOVER_FILE,
                    attempts,
                ),
                "volumeMounts": [{"name": "handover", "mountPath": HANDOVER_DIR}],
            },
        ]

    def manifest(self, spec):
        """Return the pod of an agent.

        Args:
            spec: what ``pod_agents.PodAgents`` says about the agent.
        """
        name = checked(spec["name"])
        user, group = map(int, spec["user"].split(":"))
        millis = spec["nano_cpus"] // 1_000_000
        written = [spec["data"], *spec["writable"]]
        return {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {
                "generateName": f"{name}-",
                "namespace": self.namespace,
                "labels": {
                    LABEL_AGENT: name,
                    LABEL_PLATFORM: spec["labels"][LABEL_PLATFORM],
                    LABEL_ISSUER: self.issuer,
                },
                "annotations": {LABEL_OWNER: spec["labels"][LABEL_OWNER]},
            },
            "spec": {
                "runtimeClassName": self.runtime,
                "automountServiceAccountToken": False,
                "enableServiceLinks": False,
                "shareProcessNamespace": True,
                "restartPolicy": "Always",
                "terminationGracePeriodSeconds": self.grace,
                "securityContext": {
                    "runAsNonRoot": True,
                    "runAsUser": user,
                    "runAsGroup": group,
                    "fsGroup": group,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "initContainers": self._first_steps(name),
                "containers": [
                    {
                        "name": "agent",
                        "image": spec["image"],
                        "command": _step(
                            "start_agent.sh",
                            HANDOVER_FILE,
                            spec["key_env"],
                            spec["config_path"],
                            *spec["entrypoint"],
                            *spec["command"],
                        ),
                        "env": [
                            {"name": key, "value": str(value).replace("$", "$$")}
                            for key, value in sorted(spec["env"].items())
                        ],
                        "resources": {
                            "limits": {
                                "cpu": f"{millis}m",
                                "memory": str(spec["memory"]),
                                "ephemeral-storage": str(spec["storage"]),
                            },
                            "requests": {
                                "cpu": f"{max(1, millis // 4)}m",
                                "memory": str(spec["memory_reservation"]),
                                "ephemeral-storage": "0",
                            },
                        },
                        "securityContext": LOCKED,
                        "volumeMounts": [
                            {
                                "name": "handover",
                                "mountPath": HANDOVER_DIR,
                                "readOnly": True,
                            },
                            *(
                                {"name": f"written-{index}", "mountPath": path}
                                for index, path in enumerate(written)
                            ),
                        ],
                    }
                ],
                "volumes": [
                    {
                        "name": "handover",
                        "emptyDir": {
                            "medium": "Memory",
                            "sizeLimit": self.settings["handover_size"],
                        },
                    },
                    *(
                        {
                            "name": f"written-{index}",
                            "emptyDir": {"sizeLimit": str(spec["storage"])},
                        }
                        for index, _path in enumerate(written)
                    ),
                ],
            },
        }
