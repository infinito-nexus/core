"""Kubernetes backends: the writer lease and the label the write Service selects."""

from __future__ import annotations

import datetime as dt
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import LEASE_SECONDS
from .endpoint import Endpoint
from .lock import Lock, LockError

if TYPE_CHECKING:
    from collections.abc import Callable

    Transport = Callable[[str, str, dict[str, Any] | None], tuple[int, dict[str, Any]]]

OK = 200
CREATED = 201
NOT_FOUND = 404
CONFLICT = 409
MERGE_PATCH = "application/merge-patch+json"
ENGINE_ROLE_LABEL = "infinito.nexus/engine-role"
WRITER = "writer"


def api_transport(
    server: str, token_file: str, ca_file: str, timeout: float = 2.0
) -> Transport:
    """Speak JSON to the API server as the pod's ServiceAccount.

    Args:
        server: base URL of the API server, https only.
        token_file: the projected token; read on every call, because the
            kubelet rotates it.
        ca_file: CA of the API server.
        timeout: per-request timeout in seconds; kept well under the renew
            deadline so one hung request cannot eat it.

    Returns:
        a callable ``(method, path, body) -> (status, decoded JSON)`` raising
        :class:`LockError` when the API server gave no answer.
    """
    if not server.startswith("https://"):
        raise LockError(f"API server {server!r} is not https")
    context = ssl.create_default_context(cafile=ca_file)

    def call(
        method: str, path: str, body: dict[str, Any] | None
    ) -> tuple[int, dict[str, Any]]:
        try:
            token = Path(token_file).read_text(encoding="utf-8").strip()
            request = urllib.request.Request(  # noqa: S310 - scheme checked as https above
                server.rstrip("/") + path,
                data=None if body is None else json.dumps(body).encode(),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": MERGE_PATCH
                    if method == "PATCH"
                    else "application/json",
                },
                method=method,
            )
            with urllib.request.urlopen(  # noqa: S310 - scheme checked as https above
                request, timeout=timeout, context=context
            ) as response:
                return response.status, json.loads(response.read().decode() or "{}")
        except urllib.error.HTTPError as error:
            return error.code, {"message": error.reason}
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise LockError(f"API server gave no answer to {path}: {error}") from error

    return call


class KubernetesLeaseLock(Lock):
    """One ``coordination.k8s.io`` Lease.

    Every write carries the ``resourceVersion`` it read, so of two instances
    that race for a free lease the API server accepts one.

    A lease counts as expired once this process has seen it unchanged for its
    whole duration. ``renewTime`` is written for people and never compared with
    the local clock: skew between nodes would move the writer.

    Args:
        transport: see :func:`api_transport`.
        namespace: namespace of the Lease.
        name: name of the Lease.
        identity: this instance's host id.
        ttl: lease duration in seconds.
        clock: monotonic seconds; injected so tests drive time.
    """

    def __init__(
        self,
        transport: Transport,
        namespace: str,
        name: str,
        identity: str,
        *,
        ttl: int = LEASE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._transport = transport
        self._collection = f"/apis/coordination.k8s.io/v1/namespaces/{namespace}/leases"
        self._path = f"{self._collection}/{name}"
        self._namespace = namespace
        self._name = name
        self._identity = identity
        self._ttl = ttl
        self._clock = clock
        self._seen_version: str | None = None
        self._seen_at = float("-inf")
        self._held: dict[str, Any] | None = None

    def _read(self) -> dict[str, Any] | None:
        status, lease = self._transport("GET", self._path, None)
        if status == NOT_FOUND:
            return None
        if status != OK:
            raise LockError(f"reading the lease answered {status}")
        version = lease["metadata"]["resourceVersion"]
        if version != self._seen_version:
            self._seen_version, self._seen_at = version, self._clock()
        return lease

    def _holder_of(self, lease: dict[str, Any] | None) -> str | None:
        if lease is None:
            return None
        spec = lease.get("spec") or {}
        duration = spec.get("leaseDurationSeconds") or self._ttl
        if self._clock() - self._seen_at >= duration:
            return None
        return spec.get("holderIdentity") or None

    def _write(
        self, previous: dict[str, Any] | None, identity: str
    ) -> dict[str, Any] | None:
        """Store *identity* as the holder; ``None`` when another write came first."""
        now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        before = (previous or {}).get("spec") or {}
        kept = before.get("holderIdentity") == identity
        metadata: dict[str, Any] = {"name": self._name, "namespace": self._namespace}
        if previous is not None:
            metadata = previous["metadata"]
        body = {
            "apiVersion": "coordination.k8s.io/v1",
            "kind": "Lease",
            "metadata": metadata,
            "spec": {
                "holderIdentity": identity,
                "leaseDurationSeconds": self._ttl,
                "acquireTime": before.get("acquireTime", now) if kept else now,
                "renewTime": now,
                "leaseTransitions": int(before.get("leaseTransitions") or 0)
                + (0 if kept or not identity else 1),
            },
        }
        if previous is None:
            status, lease = self._transport("POST", self._collection, body)
        else:
            status, lease = self._transport("PUT", self._path, body)
        if status == CONFLICT:
            return None
        if status not in (OK, CREATED):
            raise LockError(f"writing the lease answered {status}")
        return lease

    def acquire(self) -> bool:
        lease = self._read()
        if self._holder_of(lease) is not None:
            return False
        self._held = self._write(lease, self._identity)
        return self._held is not None

    def renew(self) -> bool:
        """
        Returns:
            Whether this instance still holds the lease. A write that timed out may
            have been stored, so after a conflict the lease is read again and
            written once more while it names this instance.
        """
        if self._held is None:
            return False
        renewed = self._write(self._held, self._identity)
        if renewed is None:
            current = self._read()
            if ((current or {}).get("spec") or {}).get(
                "holderIdentity"
            ) == self._identity:
                renewed = self._write(current, self._identity)
        self._held = renewed
        return renewed is not None

    def release(self) -> None:
        held, self._held = self._held, None
        if held is not None:
            self._write(held, "")

    def holder(self) -> str | None:
        return self._holder_of(self._read())


class WriterLabel(Endpoint):
    """The pod label the engine's write Service selects.

    The label routes; it never fences. An unreachable API server leaves it on
    a pod that has already turned read-only.

    Args:
        transport: see :func:`api_transport`.
        namespace: namespace of the engine.
        selector: label selector of every pod of the engine.
        pod: name of this pod.
    """

    def __init__(
        self, transport: Transport, namespace: str, selector: str, pod: str
    ) -> None:
        self._transport = transport
        self._pods = f"/api/v1/namespaces/{namespace}/pods"
        self._selector = selector
        self._pod = pod

    def _label(self, pod: str, value: str | None) -> None:
        status, _ = self._transport(
            "PATCH",
            f"{self._pods}/{pod}",
            {"metadata": {"labels": {ENGINE_ROLE_LABEL: value}}},
        )
        if status not in (OK, NOT_FOUND):
            raise LockError(f"labelling pod {pod} answered {status}")

    def announce(self) -> None:
        query = urllib.parse.urlencode(
            {"labelSelector": f"{self._selector},{ENGINE_ROLE_LABEL}={WRITER}"}
        )
        status, pods = self._transport("GET", f"{self._pods}?{query}", None)
        if status != OK:
            raise LockError(f"listing the writers answered {status}")
        for item in pods.get("items") or []:
            name = item["metadata"]["name"]
            if name != self._pod:
                self._label(name, None)
        self._label(self._pod, WRITER)

    def withdraw(self) -> None:
        self._label(self._pod, None)
