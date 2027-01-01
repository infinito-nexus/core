"""The store of the model: an API server with one Lease, which refuses a stale write."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING

from infinito_elector_src.kubernetes import KubernetesLeaseLock
from infinito_elector_src.lock import LockError

if TYPE_CHECKING:
    from collections.abc import Callable

    from infinito_elector_src.lock import TermLock


class Store:
    """
    Args:
        ttl: the seconds after which a lease nobody renewed is free.
        clock: the time of the model.
        is_away: whether a server does not reach the store now.
    """

    def __init__(
        self, ttl: int, clock: Callable[[], float], is_away: Callable[[str], bool]
    ) -> None:
        self._ttl, self._clock, self._is_away = ttl, clock, is_away
        self._lease: dict | None = None
        self._version = 0

    def lock(self, host: str) -> TermLock:
        """The lock as the program on *host* sees it after a start."""

        def call(method: str, _path: str, body: dict | None):
            if self._is_away(host):
                raise LockError("unreachable")
            return self._call(method, body)

        return KubernetesLeaseLock(
            call, "ns", "writer", host, ttl=self._ttl, clock=self._clock
        )

    def holder(self) -> str | None:
        """The server that has the lease, also one that no longer renews it."""
        return (self._lease and self._lease["spec"]["holderIdentity"]) or None

    def terms(self) -> int:
        """How often somebody took the lease."""
        return self._lease["spec"]["leaseTransitions"] if self._lease else 0

    def forget(self) -> None:
        """Lose everything, as a store that is set up anew."""
        self._lease = None

    def _call(self, method: str, body: dict | None):
        if method == "GET":
            return (
                (404, {}) if self._lease is None else (200, copy.deepcopy(self._lease))
            )
        known = self._lease and self._lease["metadata"]["resourceVersion"]
        if body["metadata"].get("resourceVersion") != known:
            return 409, {}
        self._version += 1
        self._lease = copy.deepcopy(body)
        self._lease["metadata"]["resourceVersion"] = str(self._version)
        return 200, copy.deepcopy(self._lease)
