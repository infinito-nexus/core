from __future__ import annotations

import json
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import SERVICE_LABEL
from utils.kubernetes.status import ENGINE_LABEL, INSTANCE, INSTANCE_LABEL
from utils.roles.db.cloudnativepg.engine import PROXY
from utils.roles.db.faults.cluster import Cluster, RoundError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

SERVER_SECONDS = 15
LOG_SECONDS = 60
PROXY_QUESTIONS = ("show info", "show servers state", "show sess all")


@dataclass(frozen=True)
class Sources:
    """
    Args:
        folder: the folder that gets one folder per round.
        statement: the text of ``sessions.sql``.
        script: the text of ``connections.sh``.
        port: the port of the engine.
        admin_port: the port the proxy answers questions on, inside its pod.
    """

    folder: Path
    statement: str
    script: str
    port: int
    admin_port: int


class Records:
    """
    Args:
        cluster: the database cluster.
        sources: what all rounds share.
        server_command: the program that runs a command on a server. It gets
            ``run``, the name of the server and the command.
        application: the namespace of the clients.
        selector: the label that marks the clients of the round.
        name: the id of the round.
    """

    def __init__(
        self,
        cluster: Cluster,
        sources: Sources,
        server_command: str,
        application: str,
        selector: str,
        name: str,
    ) -> None:
        self.cluster = cluster
        self.sources = sources
        self.server_command = shlex.split(server_command)
        self.application = application
        self.selector = selector
        self.name = name
        self.folder = sources.folder / name

    def keep(self, moment: str, database: str) -> None:
        """
        Args:
            moment: names the folder of this look.
            database: the database the clients write to.
        """
        listed = self.pods()
        self._write(
            f"{moment}/pods.json",
            json.dumps(
                [
                    {
                        "name": pod["metadata"]["name"],
                        "labels": pod["metadata"].get("labels", {}),
                        "deleted": pod["metadata"].get("deletionTimestamp"),
                        "server": pod["spec"].get("nodeName"),
                        "status": pod["status"],
                    }
                    for pod in listed
                ],
                indent=1,
            ),
        )
        reached = [
            pod
            for pod in listed
            if pod["spec"].get("nodeName") not in (None, *self.cluster.lost)
        ]
        looks = {
            **{
                f"instance-{pod['metadata']['name']}.jsonl": self._ask_instance(
                    pod["metadata"]["name"], database
                )
                for pod in reached
                if pod["metadata"]["labels"].get(ENGINE_LABEL) == self.cluster.name
                and pod["metadata"]["labels"].get(INSTANCE_LABEL) == INSTANCE
            },
            **{
                f"proxy-{pod['spec']['nodeName']}-{pod['metadata']['name']}.txt": (
                    self._ask_proxy(pod["metadata"]["name"])
                )
                for pod in reached
                if pod["metadata"]["labels"].get(SERVICE_LABEL) == PROXY
            },
            **{
                f"server-{node}.txt": self._ask_server(node, containers)
                for node, containers in containers_by_server(reached).items()
            },
        }
        self._all(moment, looks)

    def logs(self, since: str) -> None:
        """
        Args:
            since: the moment the round began, as Kubernetes writes a time.
        """
        own = (f"--namespace={self.cluster.namespace}", f"--since-time={since}")
        looks = {
            f"{pod['metadata']['name']}.log": self._read_log(pod, own)
            for pod in self.pods()
        }
        looks["events.txt"] = lambda: self.cluster.call(
            "get", "events", "--all-namespaces", "--sort-by=.lastTimestamp"
        )
        self._all("logs", looks)

    def pods(self) -> list[dict[str, Any]]:
        """
        Returns:
            The pods of the engine and the clients of the round.
        """
        found: list[dict[str, Any]] = []
        for chosen in (
            (f"--namespace={self.cluster.namespace}",),
            (f"--namespace={self.application}", f"--selector={self.selector}"),
        ):
            try:
                found += self.cluster.read("pod", *chosen)["items"]
            except RoundError as error:
                self._write("unanswered.txt", f"{chosen}: {error}\n", add=True)
        return found

    def _read_log(self, pod: Mapping[str, Any], own: tuple[str, ...]) -> Callable:
        name, space = pod["metadata"]["name"], pod["metadata"]["namespace"]
        chosen = own if space == self.cluster.namespace else (f"--namespace={space}",)
        return lambda: self.cluster.call(
            "logs",
            name,
            "--timestamps",
            "--all-containers",
            "--prefix",
            *chosen,
            seconds=LOG_SECONDS,
        )

    def _ask_instance(self, pod: str, database: str) -> Callable[[], str]:
        return lambda: self.cluster.ask_instance(
            pod, database, self.sources.statement, round=self.name
        )

    def _ask_proxy(self, pod: str) -> Callable[[], str]:
        return lambda: self.cluster.ask(
            [pod],
            ";".join(PROXY_QUESTIONS),
            "nc",
            "127.0.0.1",
            str(self.sources.admin_port),
        )

    def _ask_server(self, node: str, containers: Iterable[str]) -> Callable[[], str]:
        def ask() -> str:
            done = subprocess.run(
                [
                    *self.server_command,
                    "run",
                    node,
                    "sh",
                    "-s",
                    str(self.sources.port),
                    *containers,
                ],
                input=self.sources.script,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=SERVER_SECONDS,
                check=False,
            )
            return done.stdout

        return ask

    def _all(self, moment: str, looks: Mapping[str, Callable[[], str]]) -> None:
        with ThreadPoolExecutor(max_workers=max(len(looks), 1)) as pool:
            for name, text in zip(
                looks, pool.map(_answer, looks.values()), strict=True
            ):
                self._write(f"{moment}/{name}", text)

    def _write(self, name: str, text: str, *, add: bool = False) -> None:
        path = self.folder / name
        self.sources.folder.parent.mkdir(parents=True, exist_ok=True)
        for folder in (self.sources.folder, self.folder, path.parent):
            folder.mkdir(mode=0o700, exist_ok=True)
        with path.open("a" if add else "w", encoding="utf-8") as kept:
            kept.write(text)


def containers_by_server(pods: Iterable[Mapping[str, Any]]) -> dict[str, list[str]]:
    """
    Args:
        pods: pods as the API lists them.

    Returns:
        ``NAME=ID`` of one running container of each pod, by its server.
    """
    found: dict[str, list[str]] = {}
    for pod in pods:
        ids = [
            entry["containerID"].rpartition("/")[2]
            for entry in pod["status"].get("containerStatuses", [])
            if "running" in entry.get("state", {}) and entry.get("containerID")
        ]
        if ids:
            found.setdefault(pod["spec"]["nodeName"], []).append(
                f"{pod['metadata']['name']}={ids[0]}"
            )
    return found


def _answer(ask: Callable[[], str]) -> str:
    try:
        return ask()
    except (RoundError, OSError, subprocess.TimeoutExpired) as error:
        return f"no answer: {error}\n"
