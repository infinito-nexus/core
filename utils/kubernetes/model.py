"""What the Kubernetes backend reads out of a Compose model, and what it returns."""

from __future__ import annotations

import hashlib
import ipaddress
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

from utils.kubernetes.cluster import ENFORCE_LABEL, RESTRICTED, WARN_LABEL
from utils.kubernetes.errors import RenderError, unsupported

ROLE_LABEL = "infinito.nexus/role"
SERVICE_LABEL = "app.kubernetes.io/name"
VOLUMES_LABEL = "infinito.nexus/volumes-with"
MANAGED_LABEL = "app.kubernetes.io/managed-by"
MANAGER = "infinito"
OBJECT_LIMIT = 1024 * 1024

REPLICATED = "replicated"
SHARED = "shared"

_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|us|h|m|s)")
_SECONDS = {"us": 1e-6, "ms": 1e-3, "s": 1.0, "m": 60.0, "h": 3600.0}
_DNS_LABEL = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")


class Reach(IntEnum):
    """Who calls a port beside the services of the role and its consumers."""

    NOBODY = 0
    PROXY = 1
    EVERYONE = 2


@dataclass(frozen=True)
class Volume:
    """What role meta declares about one volume.

    Attributes:
        storage_class: the StorageClass the inventory maps the class to.
        kind: ``replicated`` or ``shared``.
        size: the requested capacity as a Kubernetes quantity.
    """

    storage_class: str
    kind: str
    size: str


@dataclass(frozen=True)
class WrittenFile:
    """A file the deploy wrote.

    Attributes:
        content: its bytes.
        executable: whether a pod may run it.
        private: whether only root may read it.
    """

    content: bytes
    executable: bool = False
    private: bool = False


@dataclass(frozen=True)
class Rights:
    """What ``rights`` of one service in role meta declares for Kubernetes.

    Attributes:
        user: ``uid`` or ``uid:gid``, ``None`` where the role names none.
        writable: the folders of the image that become empty folders of the pod.
        filled: the folders of the image that become writable and start with
            the files the image holds there, in every new pod.
        empty: the volumes that start without the files of the image, which
            holds none there. No step of the pod needs a shell for them.
        reason: why the service may run as root, ``None`` without an exception.
        account: the service account whose token the pod gets, ``None`` for a
            pod without a token. The role creates it before its first pod.
    """

    user: str | None = None
    writable: tuple[str, ...] = ()
    filled: tuple[str, ...] = ()
    empty: tuple[str, ...] = ()
    reason: str | None = None
    account: str | None = None


@dataclass(frozen=True)
class Context:
    """What the render needs beside the Compose model.

    Attributes:
        role: the role id, which is also the namespace.
        volumes: the declared storage per top-level volume key.
        written: returns what the deploy wrote at that path: the files of a
            folder by their path below it, or a single file under the path
            ``""``. It becomes read-only Secrets. ``None`` stands for every
            other path, which is refused.
        pids_limit: how many processes the cluster grants one pod.
        node_loss_seconds: how long a pod stays on a server that no longer
            answers.
        entry: the role of the entry point, which reaches every web app and is
            the only one with a port that is open to everyone.
        closed_ranges: the addresses of the servers and the ranges of pods and
            Services, which an app does not reach as part of the internet.
        dns_rule: who answers for names, as one egress rule of a NetworkPolicy.
        pull_secret: the Secret with the access to the registry of the images,
            empty where the servers need none.
        rights: what role meta declares about the user and the writable
            folders, by service.
        waiter_image: the image of the step that keeps an app from starting
            before the network rules of its pod are in force, empty where
            none waits.
        runtimes: the runtimes the cluster offers beside its ordinary one, each
            the name of a RuntimeClass.
    """

    role: str
    volumes: Mapping[str, Volume]
    written: Callable[[str], Mapping[str, WrittenFile] | None]
    pids_limit: int
    node_loss_seconds: int
    entry: str
    closed_ranges: tuple[str, ...]
    dns_rule: Mapping[str, Any]
    pull_secret: str = ""
    rights: Mapping[str, Rights] = field(default_factory=dict)
    waiter_image: str = ""
    runtimes: tuple[str, ...] = ()


@dataclass
class Rendered:
    """The manifests of one role.

    Attributes:
        base: namespace, its policies, Secrets, claims and Services; applied
            first and in this order.
        waves: workloads in start order; each wave converges before the next.
        unused: why a Compose key of the role has no effect, by the key.
    """

    base: list[dict[str, Any]] = field(default_factory=list)
    waves: list[list[dict[str, Any]]] = field(default_factory=list)
    unused: dict[str, str] = field(default_factory=dict)

    def manifests(self) -> list[dict[str, Any]]:
        """
        Returns:
            Every manifest in the order it is applied.
        """
        return [*self.base, *(item for wave in self.waves for item in wave)]


def namespace_labels(role: str, level: str = RESTRICTED) -> dict[str, str]:
    """
    Args:
        role: the role id.
        level: the level of Pod Security the pods of the role need.

    Returns:
        Every label the namespace of the role carries. On a customer's cluster
        the administrator sets them all, the deploy account may add none.
    """
    return {
        ROLE_LABEL: role,
        MANAGED_LABEL: MANAGER,
        ENFORCE_LABEL: level,
        WARN_LABEL: RESTRICTED,
    }


def is_loopback(address: str) -> bool:
    return address.startswith("127.") or address.strip("[]") == "::1"


def is_every_address(address: str) -> bool:
    return not address or ipaddress.ip_address(address.strip("[]")).is_unspecified


def content_name(name: str, data: Mapping[str, bytes]) -> str:
    """
    Args:
        name: what a Secret holds.
        data: its content per key.

    Returns:
        The name of the Secret, which follows the content: new content starts
        new pods, and a pod that still runs keeps the files it started with.
    """
    digest = hashlib.sha256(repr(sorted(data.items())).encode()).hexdigest()
    return f"{name}-{digest[:10]}"


def seconds(value: Any) -> float:
    """
    Args:
        value: a Compose duration such as ``1m30s``, or a number of seconds.

    Returns:
        The duration in seconds.
    """
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    parts = _DURATION.findall(text)
    if not parts or "".join(number + unit for number, unit in parts) != text:
        raise RenderError(f"{value!r} is no duration")
    return sum(float(number) * _SECONDS[unit] for number, unit in parts)


def is_dns_label(name: Any) -> bool:
    return isinstance(name, str) and _DNS_LABEL.fullmatch(name) is not None


def dns_label(name: str, where: str) -> str:
    """
    Args:
        name: a Compose name.
        where: the location named in an error.

    Returns:
        The name as a DNS label.
    """
    label = re.sub(r"[^a-z0-9-]", "-", name.lower()).strip("-")
    if not is_dns_label(label):
        raise RenderError(f"{where}: {name!r} makes no DNS label")
    return label


def is_one_shot(name: str, services: Mapping[str, Mapping[str, Any]]) -> bool:
    """
    Args:
        name: a Compose service.
        services: every service of the role.

    Returns:
        Whether the service runs to completion: another service waits for that,
        or its restart policy never starts it again. ``on-failure`` alone says
        nothing about it, servers carry it too.
    """
    deploy = services[name].get("deploy") or {}
    policy = (deploy.get("restart_policy") or {}).get("condition")
    if policy == "none" or str(services[name].get("restart")) == "no":
        return True
    return any(
        condition.get("condition") == "service_completed_successfully"
        for service in services.values()
        for dependency, condition in _dependencies(service).items()
        if dependency == name
    )


def _dependencies(service: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    declared = service.get("depends_on") or {}
    if isinstance(declared, Mapping):
        return {name: dict(entry or {}) for name, entry in declared.items()}
    return {name: {} for name in declared}


def order(role: str, services: Mapping[str, Mapping[str, Any]]) -> list[list[str]]:
    """
    Args:
        role: the role id, for an error.
        services: the services to start.

    Returns:
        The services in waves: each starts after everything it depends on.
    """
    remaining = {
        name: {item for item in _dependencies(service) if item in services}
        for name, service in services.items()
    }
    for name, service in services.items():
        for dependency, entry in _dependencies(service).items():
            if dependency not in services and entry.get("required", True):
                raise unsupported(
                    role,
                    name,
                    "depends_on",
                    f"{dependency!r} is no service of the role",
                )
    waves: list[list[str]] = []
    while remaining:
        ready = sorted(name for name, needs in remaining.items() if not needs)
        if not ready:
            raise RenderError(
                f"{role}: the services {', '.join(sorted(remaining))} wait for each other"
            )
        waves.append(ready)
        remaining = {
            name: needs - set(ready)
            for name, needs in remaining.items()
            if name not in ready
        }
    return waves
