from __future__ import annotations

import base64
import json
import subprocess
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.kubernetes.model import SERVICE_LABEL
from utils.kubernetes.stack import PART_LABEL
from utils.kubernetes.status import HEALTHY
from utils.roles.db.cloudnativepg.engine import PROXY
from utils.roles.db.kubernetes import WRITER_SUFFIX

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from utils.failover.checker import CheckerRun

DEFINITION = "clusters.postgresql.cnpg.io"
PROGRAMS = PROJECT_ROOT / "roles/svc-db-postgres/tests/e2e/cli/kubernetes"
LEASES = ("kube-controller-manager", "kube-scheduler")
CALL_SECONDS = 15
POLL_SECONDS = 1


class RoundError(Exception):
    pass


def text_of(name: str) -> str:
    return read_text(str(PROGRAMS / name))


class Cluster:
    """
    Args:
        kubectl: the program.
        access: the access file of each server that runs the API, by its name.
        namespace: the namespace of the engine.
        name: the name of the cluster.
        engine: the name of the container of an instance.
    """

    def __init__(
        self,
        kubectl: str,
        access: Mapping[str, str],
        namespace: str,
        name: str,
        engine: str,
    ) -> None:
        self.kubectl = kubectl
        self.access = dict(access)
        self.namespace = namespace
        self.name = name
        self.engine = engine
        self.lost: set[str] = set()

    def call(
        self, *arguments: str, data: str | None = None, seconds: int = CALL_SECONDS
    ) -> str:
        """
        Args:
            arguments: those of kubectl.
            data: its standard input.
            seconds: how long one call may take.

        Returns:
            The output of the first server that answers.

        Raises:
            RoundError: none of them does.
        """
        said = []
        for node, path in self.access.items():
            if node in self.lost:
                continue
            try:
                done = subprocess.run(
                    [self.kubectl, "--kubeconfig", path, *arguments],
                    input=data,
                    capture_output=True,
                    text=True,
                    timeout=seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                said.append(f"{node}: no answer within {seconds} seconds")
                continue
            if done.returncode == 0:
                return done.stdout
            said.append(f"{node}: {done.stderr.strip()}")
        raise RoundError(f"kubectl {arguments[0]}: {'; '.join(said)}")

    def read(self, *arguments: str) -> dict[str, Any]:
        return json.loads(self.call("get", *arguments, "--output=json"))

    def own(self, *arguments: str) -> dict[str, Any]:
        return self.read(*arguments, f"--namespace={self.namespace}")

    def state(self) -> dict[str, Any]:
        return self.own(DEFINITION, self.name)

    def writer(self) -> tuple[str, str]:
        """
        Returns:
            The pod of the writer and its server.
        """
        pod = self.state()["status"]["currentPrimary"]
        return pod, self.own("pod", pod)["spec"]["nodeName"]

    def replicas(self) -> dict[str, str]:
        """
        Returns:
            The server of each replica, by the pod.
        """
        state = self.state()["status"]
        return {
            pod: self.own("pod", pod)["spec"]["nodeName"]
            for pod in sorted(state["instanceNames"])
            if pod != state["currentPrimary"]
        }

    def servers(self) -> list[str]:
        return [item["metadata"]["name"] for item in self.read("node")["items"]]

    def login(self, application: str) -> dict[str, str]:
        """
        Args:
            application: the role id of an app.

        Returns:
            The ``username`` and ``password`` the app gets.
        """
        listed = self.own("secret", f"--selector={PART_LABEL}={application}")["items"]
        if len(listed) != 1:
            raise RoundError(f"{application} has {len(listed)} logins, not one")
        return {
            key: base64.b64decode(value).decode()
            for key, value in listed[0]["data"].items()
        }

    def database(self, application: str) -> str:
        chosen = f"--selector={PART_LABEL}={application}"
        listed = self.own("databases.postgresql.cnpg.io", chosen)["items"]
        return listed[0]["spec"]["name"]

    def address(self, service: str) -> str:
        return self.own("service", service)["spec"]["clusterIP"]

    def places(self) -> dict[str, list[str]]:
        """
        Returns:
            The servers of what a fault may hit beside the writer: the name
            service and the holders of the control plane.
        """
        dns = self.read(
            "pod", "--namespace=kube-system", "--selector=k8s-app=kube-dns"
        )["items"]
        held = self.read("lease", "--namespace=kube-system")["items"]
        return {
            "name service": [item["spec"].get("nodeName", "") for item in dns],
            "control plane": [
                str(item["spec"].get("holderIdentity", "")).partition("_")[0]
                for item in held
                if item["metadata"]["name"] in LEASES
            ],
        }

    def gaps(self) -> list[str]:
        """
        Returns:
            What keeps the cluster from its full strength.
        """
        found = []
        for node in self.read("node")["items"]:
            ready = next(
                c for c in node["status"]["conditions"] if c["type"] == "Ready"
            )
            if ready["status"] != "True":
                found.append(f"server {node['metadata']['name']} is not ready")
        state = self.state()
        status, wanted = state["status"], state["spec"]["instances"]
        if status.get("phase") != HEALTHY or status.get("readyInstances") != wanted:
            found.append(
                f"{status.get('readyInstances', 0)} of {wanted} instances, "
                f"{status.get('phase')}"
            )
        for item in self.own("daemonset")["items"]:
            seen = item["status"]
            if seen["numberReady"] != seen["desiredNumberScheduled"]:
                found.append(f"{item['metadata']['name']} does not run everywhere")
        return found

    def wait_whole(self, seconds: int) -> float:
        """
        Args:
            seconds: how long the cluster may take.

        Returns:
            The seconds until everything ran.
        """
        started = time.monotonic()
        said = ["no answer"]
        while time.monotonic() - started < seconds:
            try:
                said = self.gaps()
            except RoundError as error:
                said = [str(error)]
            if not said:
                return time.monotonic() - started
            time.sleep(POLL_SECONDS)
        raise RoundError(f"not whole after {seconds} seconds: {'; '.join(said)}")

    def administrator(self, database: str, statement: str, **values: object) -> str:
        """
        Args:
            database: the database to connect to.
            statement: the SQL, which names a value as psql does: ``:'name'``.
            values: the values by their names.

        Returns:
            What the writer answers.
        """
        return self.ask_instance(
            f"service/{self.name}{WRITER_SUFFIX}", database, statement, **values
        )

    def ask_instance(
        self, instance: str, database: str, statement: str, **values: object
    ) -> str:
        """
        Args:
            instance: the pod of an instance, or the Service that leads to one.
            database: the database to connect to.
            statement: the SQL, as :meth:`administrator` takes it.
            values: the values by their names.

        Returns:
            What this instance answers.
        """
        return self.ask(
            [instance, f"--container={self.engine}"],
            statement,
            "psql",
            f"--dbname={database}",
            "--quiet",
            "--tuples-only",
            "--no-align",
            *(f"--set={name}={value}" for name, value in values.items()),
        )

    def ask(self, place: Sequence[str], given: str, *command: str) -> str:
        """
        Args:
            place: the arguments that name a pod and its container.
            given: what the command reads. It travels as an argument, because the
                input of ``kubectl exec`` can lose its end without an error.
            command: the command.

        Returns:
            What the command answers.
        """
        return self.run_in(place, "sh", "-c", text_of("ask.sh"), "sh", given, *command)

    def run_in(self, place: Sequence[str], *command: str) -> str:
        """
        Args:
            place: the arguments that name a pod and its container.
            command: the command, which gets no input.

        Returns:
            Its output.
        """
        space = f"--namespace={self.namespace}"
        return self.call("exec", space, *place, "--", *command)

    def drop_write(self, database: str, run: CheckerRun) -> int:
        """
        Args:
            database: the database of the client.
            run: its records so far.

        Returns:
            The confirmed write that is deleted now, the middle one.
        """
        confirmed = sorted(run.acks)
        chosen = confirmed[len(confirmed) // 2]
        self.administrator(
            database,
            text_of("drop_write.sql"),
            run=run.run_id,
            seq=chosen,
        )
        return chosen

    def hold_back(self, pod: str, script: str, seconds: int) -> None:
        """
        Args:
            pod: the pod of a replica.
            script: the text of ``fall_behind.sh``.
            seconds: how long the replica receives nothing.
        """
        place = [pod, f"--container={self.engine}"]
        given = (str(seconds), text_of("receiver.sql"))
        self.run_in(place, "sh", "-c", script, "sh", *given)

    def bytes_behind(self, pod: str) -> int:
        """
        Args:
            pod: the pod of a replica.

        Returns:
            How much of the log of the writer the replica did not receive yet.
        """
        received = self.ask_instance(pod, "postgres", text_of("received.sql"))
        behind = text_of("bytes_behind.sql")
        return int(self.administrator("postgres", behind, received=received.strip()))

    def remove(self, pod: str) -> None:
        self.call(
            "delete",
            "pod",
            pod,
            f"--namespace={self.namespace}",
            "--force",
            "--grace-period=0",
            "--wait=false",
        )

    def delete_proxy(self, node: str) -> None:
        """
        Args:
            node: the server whose proxy is gone at once.
        """
        pods = self.own("pod", f"--selector={SERVICE_LABEL}={PROXY}")["items"]
        chosen = next(
            pod["metadata"]["name"]
            for pod in pods
            if pod["spec"].get("nodeName") == node
            and "deletionTimestamp" not in pod["metadata"]
        )
        self.remove(chosen)

    def move_writer(self, pod: str) -> str:
        """
        Args:
            pod: the pod of the writer.

        Returns:
            The replica that is asked to take over, as an administrator asks
            for it with the plugin of the operator.
        """
        status = self.state()["status"]
        healthy = status["instancesStatus"]["healthy"]
        chosen = next(name for name in sorted(healthy) if name != pod)
        asked = {
            "targetPrimary": chosen,
            "targetPrimaryTimestamp": datetime.now(tz=UTC).isoformat(),
            "phase": "Switchover in progress",
            "phaseReason": f"Switching over to {chosen}",
        }
        self.call(
            "patch",
            DEFINITION,
            self.name,
            f"--namespace={self.namespace}",
            "--subresource=status",
            "--type=merge",
            f"--patch={json.dumps({'status': asked})}",
        )
        return chosen
