from __future__ import annotations

import base64
import json
import subprocess
import time
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.kubernetes.model import SERVICE_LABEL
from utils.kubernetes.stack import PART_LABEL
from utils.roles.db.cluster.proxy import PROXY
from utils.roles.db.kubernetes import WRITER_SUFFIX

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from utils.failover.checker import CheckerRun

SHARED = "svc-db-postgres"
LEASES = ("kube-controller-manager", "kube-scheduler")
CALL_SECONDS = 15
POLL_SECONDS = 1


class RoundError(Exception):
    pass


def text_of(role: str, name: str) -> str:
    """
    Args:
        role: the role of an engine, ``SHARED`` for what all engines use.
        name: a program or a statement of its tests on Kubernetes.

    Returns:
        The text of that file.
    """
    folder = PROJECT_ROOT / "roles" / role / "tests/e2e/cli/kubernetes"
    return read_text(str(folder / name))


class Cluster:
    """What every engine has in common. A class per engine adds how it is asked.

    Args:
        kubectl: the program.
        access: the access file of each server that runs the API, by its name.
        namespace: the namespace of the engine.
        name: the name of the cluster.
        engine: the name of the container of an instance.

    Attributes:
        PLACE: what the clients call the place of an app in the engine.
        LABEL: the label of an instance that names its cluster.
        ROLE: the role that holds its statements.
        UNIT: what :meth:`behind` counts.
    """

    PLACE = "DATABASE"
    LABEL = ""
    ROLE = ""
    UNIT = ""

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

    def image(self, service: Mapping[str, Any]) -> str:
        """
        Args:
            service: the settings of the engine from its meta.

        Returns:
            The image of its instances, which also holds the programs of the
            clients.
        """
        raise NotImplementedError

    def writer(self) -> tuple[str, str]:
        """
        Returns:
            The pod of the writer and its server.
        """
        raise NotImplementedError

    def replicas(self) -> dict[str, str]:
        """
        Returns:
            The server of each replica, by the pod.
        """
        raise NotImplementedError

    def database(self, application: str) -> str:
        """
        Args:
            application: the role id of an app.

        Returns:
            The place of the app in the engine.
        """
        raise NotImplementedError

    def direct(self, port: int) -> tuple[str, int]:
        """
        Args:
            port: the one of the proxy.

        Returns:
            The Service that leads to the writer without the proxy, and its port.
        """
        raise NotImplementedError

    def engine_gaps(self) -> list[str]:
        """
        Returns:
            What the instances lack.
        """
        raise NotImplementedError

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
        raise NotImplementedError

    def move_writer(self, pod: str) -> None:
        """
        Args:
            pod: the pod of the writer, which hands the writes over.
        """
        raise NotImplementedError

    def hold_back(self, pod: str, script: str, seconds: int, database: str) -> None:
        """
        Args:
            pod: the pod of a replica.
            script: the text of ``fall_behind.sh`` of the engine.
            seconds: how long the replica falls behind.
            database: the database the clients write to.
        """
        raise NotImplementedError

    def behind(self, pod: str) -> int:
        """
        Args:
            pod: the pod of a replica.

        Returns:
            How much of what the writer wrote it lacks, in ``UNIT``.
        """
        raise NotImplementedError

    def falls_behind(self, replicas: Sequence[str]) -> list[str]:
        """
        Args:
            replicas: the pods of the replicas that stay.

        Returns:
            Those that fall behind before the fault.
        """
        return [max(replicas)]

    def differing(self, database: str) -> list[str] | None:
        """
        Args:
            database: the database the clients wrote to.

        Returns:
            The replicas that hold other rows of the clients than the writer,
            None for an engine this test does not compare.
        """
        return None

    def text(self, name: str) -> str:
        return text_of(self.ROLE, name)

    def is_instance(self, labels: Mapping[str, str]) -> bool:
        """
        Args:
            labels: those of a pod.

        Returns:
            Whether the pod is an instance of the cluster.
        """
        return labels.get(self.LABEL) == self.name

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
        found += self.engine_gaps()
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
            statement: the SQL, which names a value as the client of the engine
                does: ``:'name'`` for PostgreSQL and ``@name`` for MariaDB.
            values: the values by their names.

        Returns:
            What the writer answers.
        """
        return self.ask_instance(
            f"service/{self.name}{WRITER_SUFFIX}", database, statement, **values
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
        program = text_of(SHARED, "ask.sh")
        return self.run_in(place, "sh", "-c", program, "sh", given, *command)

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
        self.delete_write(database, run.run_id, chosen)
        return chosen

    def delete_write(self, database: str, run_id: str, number: int) -> None:
        """
        Args:
            database: the database of the client.
            run_id: the name of its run.
            number: the write to delete.
        """
        self.administrator(
            database, self.text("drop_write.sql"), run=run_id, seq=number
        )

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

    def remove_all(self) -> None:
        self.remove(f"--selector={self.LABEL}={self.name}")

    def take_volume(self, pod: str) -> None:
        """
        Args:
            pod: the pod of an instance that loses its volume and ends. The
                name of its own claim is the one of the pod or ends with it.
        """
        mounted = [
            volume["persistentVolumeClaim"]["claimName"]
            for volume in self.own("pod", pod)["spec"]["volumes"]
            if "persistentVolumeClaim" in volume
        ]
        self.call(
            "delete",
            "persistentvolumeclaim",
            *(name for name in mounted if f"-{name}".endswith(f"-{pod}")),
            f"--namespace={self.namespace}",
            "--wait=false",
        )
        self.remove(pod)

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
