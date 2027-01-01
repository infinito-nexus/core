"""
Usage: python -m utils.kubernetes.forget SERVER [--ssh-port PORT] [--kubectl PROGRAM]

Takes a server that never comes back out of the cluster, together with the
instances of the central engines on it. Their volumes lie on its disk, so
Kubernetes would wait for it for ever. An empty server under the same or another
name then gets new instances, which copy the data.

Exit codes:
    0: the cluster no longer knows the server.
    1: it changed nothing, or a call failed. The output says why, and the same
        command can run again.
"""

from __future__ import annotations

import argparse
import json
import re
import socket
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from utils.kubernetes.cluster import ClusterError
from utils.kubernetes.engines import REPLICATED
from utils.kubernetes.servers import REACHED_BY, answers

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from utils.kubernetes.engines import Engine

    Call = Callable[..., str]

OBJECT_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?")
HOSTNAME = "kubernetes.io/hostname"
SSH_PORT = 22
SSH_SECONDS = 5
CALL_SECONDS = 60


def caller(kubectl: str) -> Call:
    """
    Args:
        kubectl: the program that reaches the cluster.

    Returns:
        A function that calls it and returns what it prints.
    """

    def run(*words: str) -> str:
        done = subprocess.run(
            [kubectl, *words, f"--request-timeout={CALL_SECONDS}s"],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode:
            raise ClusterError(f"kubectl {words[0]}: {done.stderr.strip()}")
        return done.stdout

    return run


def listed(kube: Call, kind: str) -> list[dict[str, Any]]:
    """
    Args:
        kube: the function of :func:`caller`.
        kind: a kind of object, in every namespace.

    Raises:
        ClusterError: an object has a name that could mean something else in a
            command.
    """
    found = json.loads(kube("get", kind, "--all-namespaces", "--output=json"))["items"]
    for item in found:
        marks = item["metadata"]
        for name in (marks["name"], marks.get("namespace", marks["name"])):
            if not OBJECT_NAME.fullmatch(name):
                raise ClusterError(f"{name!r} is no name of an object")
    return found


def servers_of(volume: dict[str, Any]) -> set[str]:
    """
    Args:
        volume: a PersistentVolume.

    Returns:
        The servers it can be used on, none when it is bound to none.
    """
    rule = (volume["spec"].get("nodeAffinity") or {}).get("required") or {}
    return {
        name
        for term in rule.get("nodeSelectorTerms", ())
        for part in term.get("matchExpressions", ())
        if part["key"] == HOSTNAME and part["operator"] == "In"
        for name in part["values"]
    }


def instances_on(
    server: str, claims: list[dict[str, Any]], volumes: list[dict[str, Any]]
) -> Iterator[tuple[dict[str, Any], Engine]]:
    """
    Args:
        server: the name of a server.
        claims: every claim of the cluster.
        volumes: every volume of the cluster.

    Yields:
        Each claim of a central engine whose data lies on that server only.
    """
    there = {
        item["metadata"]["name"] for item in volumes if servers_of(item) == {server}
    }
    for claim in claims:
        marks = claim["metadata"].get("labels") or {}
        for engine in REPLICATED.values():
            is_there = claim["spec"].get("volumeName") in there
            if is_there and engine.cluster_of(marks):
                yield claim, engine


def has_writer_elsewhere(
    server: str, claim: dict[str, Any], engine: Engine, pods: list[dict[str, Any]]
) -> bool:
    """
    Args:
        server: the server that is lost.
        claim: the claim of an instance on it.
        engine: the engine it belongs to.
        pods: every pod of the cluster.

    Returns:
        Whether another server has an instance that takes writes, because it alone
        surely holds every confirmed one, or for an engine that does not mark this
        instance one that reaches it.
    """
    own = claim["metadata"]
    wanted = {engine.label: own["labels"][engine.label], **engine.writer}.items()
    return any(
        pod["metadata"]["namespace"] == own["namespace"]
        and wanted <= (pod["metadata"].get("labels") or {}).items()
        and pod["spec"].get("nodeName") not in (None, server)
        and "deletionTimestamp" not in pod["metadata"]
        and answers(pod)
        for pod in pods
    )


def is_open(address: str, port: int) -> bool:
    try:
        socket.create_connection((address, port), timeout=SSH_SECONDS).close()
    except OSError:
        return False
    return True


def why_not(
    name: str,
    server: dict[str, Any],
    port: int,
    instances: list[tuple[dict[str, Any], Engine]],
    pods: list[dict[str, Any]],
) -> str:
    """
    Args:
        name: the name of the server to forget.
        server: the server as the cluster lists it.
        port: its SSH port.
        instances: the claims of the central engines on it.
        pods: every pod of the cluster.

    Returns:
        Why it has to stay, empty when it may go.
    """
    if answers(server):
        return f"Kubernetes calls {name} ready"
    for entry in server["status"].get("addresses") or ():
        if entry["type"] in REACHED_BY and is_open(entry["address"], port):
            return f"{name} answers on {entry['address']}, port {port}"
    for claim, engine in instances:
        if not has_writer_elsewhere(name, claim, engine, pods):
            place = claim["metadata"]
            return (
                f"{place['namespace']} has no writer on another server, and "
                f"{place['name']} may hold the only copy of its data"
            )
    return ""


def forget(kube: Call, name: str, port: int, say: Callable[[str], Any]) -> None:
    """
    The server goes last. As long as the cluster knows it, a run that broke off
    can be made again with all its checks. The pods go with their volumes,
    because a new server of the same name would start them once more, and they
    would wait there for a volume that is gone.

    Args:
        kube: the function of :func:`caller`.
        name: the name of the server.
        port: its SSH port.
        say: takes a line for the administrator.

    Raises:
        ClusterError: the cluster does not know the server, or the server has to
            stay, or a call failed.
    """
    servers = {item["metadata"]["name"]: item for item in listed(kube, "nodes")}
    if name not in servers:
        raise ClusterError(
            f"the cluster does not know {name}, it has {', '.join(sorted(servers))}"
        )
    pods = listed(kube, "pods")
    instances = [
        *instances_on(
            name,
            listed(kube, "persistentvolumeclaims"),
            listed(kube, "persistentvolumes"),
        )
    ]
    refusal = why_not(name, servers[name], port, instances, pods)
    if refusal:
        raise ClusterError(f"{refusal}. Nothing was changed")
    for claim, engine in instances:
        own = claim["metadata"]
        space = f"--namespace={own['namespace']}"
        kube("delete", "persistentvolumeclaim", own["name"], space, "--wait=false")
        say(f"removed the volume {own['name']} of {own['namespace']}")
        for pod in pods:
            marks = pod["metadata"].get("labels") or {}
            if (
                pod["metadata"]["namespace"] == own["namespace"]
                and marks.get(engine.label) == own["labels"][engine.label]
                and pod["spec"].get("nodeName") == name
            ):
                kube(
                    "delete",
                    "pod",
                    pod["metadata"]["name"],
                    space,
                    "--force",
                    "--grace-period=0",
                    "--ignore-not-found",
                    "--wait=false",
                )
    kube("delete", "node", name, "--wait=false")
    say(f"the cluster no longer knows {name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m utils.kubernetes.forget")
    parser.add_argument("server")
    parser.add_argument("--ssh-port", type=int, default=SSH_PORT)
    parser.add_argument("--kubectl", default="kubectl")
    args = parser.parse_args(argv)
    try:
        forget(caller(args.kubectl), args.server, args.ssh_port, print)
    except ClusterError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
