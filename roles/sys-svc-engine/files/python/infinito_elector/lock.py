"""Lock backends: one named lease, held by at most one instance at a time, and
the note one instance leaves for the others."""

from __future__ import annotations

import abc
import base64
import http.client
import json
import ssl
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Any

from . import LEASE_SECONDS

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


EMPTY_NOTE_SECONDS = 120


class LockError(Exception):
    """The coordination store could not be reached or answered garbage.

    The elector treats it as "not renewed": it never assumes the lease is
    still held, so a lost store fails closed.
    """


class Lock(abc.ABC):
    """One lease identified by a key, held on behalf of one identity."""

    @abc.abstractmethod
    def acquire(self) -> bool:
        """Take the lease if nobody holds it. ``True`` when this identity now
        holds it."""

    @abc.abstractmethod
    def renew(self) -> bool:
        """Extend the lease. ``False`` when it is no longer held by this
        identity; :class:`LockError` when the store cannot tell."""

    @abc.abstractmethod
    def release(self) -> None:
        """Give the lease up so another instance can take it at once."""

    @abc.abstractmethod
    def holder(self) -> str | None:
        """The identity currently holding the lease, ``None`` when free."""


class TermLock(Lock):
    """A lease that counts how often it was taken.

    Attributes:
        term: the number of the latest time this identity took the lease. No other
            time has the same one, and a later time has a higher one.
    """

    term: int = 0

    @abc.abstractmethod
    def acquire(self, above: int = 0) -> bool:
        """Take the lease if nobody holds it.

        Args:
            above: a term that was in use. The new one is higher, also when the
                store has lost its own count.
        """


class Note(abc.ABC):
    """A word one instance leaves for the others, and when it gave it.

    The time is the store's own count of writes, never a clock: a word counts
    only when it is newer than the question somebody asked.

    Attributes:
        place: what a message calls the store the note is in.
    """

    place: str

    @abc.abstractmethod
    def publish(self) -> None:
        """Give the word, again when it stands already."""

    @abc.abstractmethod
    def withdraw(self) -> None:
        """Take the word back, whichever process of this instance gave it."""

    @abc.abstractmethod
    def revisions(self) -> tuple[int, int]:
        """
        Returns:
            The store's revision now, and the one at which the word was given,
            else 0.
        """


def silent_peers(
    peers: Sequence[str],
    note: Callable[[str], Note],
    asked_at: int | None,
) -> tuple[int, list[str]]:
    """Name the peers that gave no word "empty" since the founder's question.

    Args:
        peers: every other instance's host id.
        note: maps a host id to its "I am empty" key.
        asked_at: revision of the question; ``None`` asks now.

    Returns:
        The revision of the question and the silent peers. A word older than
        the question is silence, for its peer may have got data since. A
        store behind the given revision was rebuilt, so the question is new.
    """
    words = {peer: note(peer).revisions() for peer in peers}
    now = min((store for store, _ in words.values()), default=0)
    asked = now if asked_at is None else min(asked_at, now)
    return asked, [peer for peer, (_, given_at) in words.items() if given_at <= asked]


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _unb64(text: str) -> str:
    return base64.b64decode(text.encode()).decode()


def http_transport(
    endpoints: list[str], timeout: float = 2.0, ca_file: str | None = None
) -> Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]:
    """POST JSON to the etcd v3 gRPC gateway, trying each endpoint in turn.

    The endpoint that answered last is tried first, so a member on a lost
    node costs one timeout instead of one per call.

    Args:
        endpoints: base URLs such as ``http://etcd-a:2379``.
        timeout: per-request timeout in seconds; kept well under the renew
            deadline so one hung endpoint cannot eat it.
        ca_file: CA that signed the etcd server certificates; ``None`` keeps
            the system trust store. Explicit, because the deploy's CA trust
            override sets ``SSL_CERT_FILE`` to the project CA bundle.

    Returns:
        a callable ``(path, body, headers) -> decoded JSON`` raising
        :class:`LockError` once every endpoint failed.
    """

    context = ssl.create_default_context(cafile=ca_file) if ca_file else None
    order = list(endpoints)

    def answered(endpoint: str) -> None:
        order.remove(endpoint)
        order.insert(0, endpoint)

    def post(
        path: str, body: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        last: Exception | None = None
        for endpoint in list(order):
            if not endpoint.startswith(("http://", "https://")):
                raise LockError(f"etcd endpoint {endpoint!r} is not http(s)")
            request = urllib.request.Request(  # noqa: S310 - scheme checked as http(s) above
                endpoint.rstrip("/") + path,
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json", **headers},
                method="POST",
            )
            try:
                with urllib.request.urlopen(  # noqa: S310 - scheme checked as http(s) above
                    request, timeout=timeout, context=context
                ) as response:
                    reply = json.loads(response.read().decode() or "{}")
            except urllib.error.HTTPError as error:
                if not 400 <= error.code < 500:
                    last = error
                    continue
                answered(endpoint)
                try:
                    reply = json.loads(error.read().decode() or "{}")
                except (http.client.HTTPException, ValueError):
                    reply = {}
                return {"code": error.code, "error": error.reason, **reply}
            except (http.client.HTTPException, OSError, ValueError) as error:
                last = error
            else:
                answered(endpoint)
                return reply
        raise LockError(f"no etcd endpoint answered {path}: {last}")

    return post


class EtcdLeaseLock(Lock, Note):
    """An etcd v3 lease bound to one key, spoken over the JSON gateway.

    Acquiring is a transaction that puts the key only while its create
    revision is 0, i.e. nobody holds it; the key carries the lease, so a
    holder that stops renewing loses the key when the lease expires.

    Args:
        transport: ``(path, body, headers) -> dict``; see
            :func:`http_transport`.
        key: the lock key, e.g. ``/infinito/mariadb/writer``.
        identity: this instance's host id, stored as the key's value.
        ttl: lease TTL in seconds.
        user: etcd user, or ``None`` when auth is off.
        password: that user's password.
    """

    place = "etcd"

    def __init__(
        self,
        transport: Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]],
        key: str,
        identity: str,
        *,
        ttl: int = LEASE_SECONDS,
        user: str | None = None,
        password: str | None = None,
    ) -> None:
        self._transport = transport
        self._key = key
        self._identity = identity
        self._ttl = ttl
        self._user = user
        self._password = password
        self._token: str | None = None
        self._lease: str | None = None

    def _call(
        self, path: str, body: dict[str, Any], retry: bool = True
    ) -> dict[str, Any]:
        headers = {}
        cached = self._token is not None
        if self._user:
            if self._token is None:
                self._token = self._transport(
                    "/v3/auth/authenticate",
                    {"name": self._user, "password": self._password or ""},
                    {},
                ).get("token")
                if not self._token:
                    raise LockError("etcd refused the elector's credentials")
            headers["Authorization"] = self._token
        try:
            reply = self._transport(path, body, headers)
        except LockError:
            if not (self._user and cached and retry):
                raise
            self._token = None
            return self._call(path, body, retry=False)
        if reply.get("error") or reply.get("code"):
            self._token = None
            if self._user and cached and retry:
                return self._call(path, body, retry=False)
            raise LockError(
                f"etcd {path}: {reply.get('error') or reply.get('message')}"
            )
        return reply

    def _value(self) -> tuple[str | None, str | None]:
        reply = self._call("/v3/kv/range", {"key": _b64(self._key)})
        kvs = reply.get("kvs") or []
        if not kvs:
            return None, None
        return _unb64(kvs[0].get("value", "")), str(kvs[0].get("lease", "")) or None

    def acquire(self) -> bool:
        lease = self._call("/v3/lease/grant", {"TTL": self._ttl}).get("ID")
        if not lease:
            raise LockError("etcd granted no lease")
        reply = self._call(
            "/v3/kv/txn",
            {
                "compare": [
                    {
                        "key": _b64(self._key),
                        "target": "CREATE",
                        "result": "EQUAL",
                        "create_revision": "0",
                    }
                ],
                "success": [
                    {
                        "request_put": {
                            "key": _b64(self._key),
                            "value": _b64(self._identity),
                            "lease": lease,
                        }
                    }
                ],
            },
        )
        if reply.get("succeeded"):
            self._lease = str(lease)
            return True
        self._call("/v3/lease/revoke", {"ID": lease})
        return False

    def renew(self) -> bool:
        if self._lease is None:
            return False
        reply = self._call("/v3/lease/keepalive", {"ID": self._lease})
        result = reply.get("result", reply)
        if int(result.get("TTL", 0) or 0) <= 0:
            self._lease = None
            return False
        holder, lease = self._value()
        if holder != self._identity or lease != self._lease:
            self._lease = None
            return False
        return True

    def release(self) -> None:
        lease, self._lease = self._lease, None
        if lease is not None:
            self._call("/v3/lease/revoke", {"ID": lease})

    def holder(self) -> str | None:
        return self._value()[0]

    def publish(self) -> None:
        """Write the key whoever wrote it before: a note that expires with its
        lease, not a lock."""
        lease = self._call("/v3/lease/grant", {"TTL": self._ttl}).get("ID")
        if not lease:
            raise LockError("etcd granted no lease")
        self._call(
            "/v3/kv/put",
            {"key": _b64(self._key), "value": _b64(self._identity), "lease": lease},
        )

    def withdraw(self) -> None:
        """Delete the key, whichever process published it."""
        self._call("/v3/kv/deleterange", {"key": _b64(self._key)})

    def revisions(self) -> tuple[int, int]:
        """Tell when the key was written, in etcd's own count of writes.

        Returns:
            The store's revision now, and the one at which this identity
            wrote the key, else 0.
        """
        reply = self._call("/v3/kv/range", {"key": _b64(self._key)})
        own = [
            entry
            for entry in reply.get("kvs") or []
            if entry.get("value") == _b64(self._identity)
        ]
        try:
            return (
                int(reply["header"]["revision"]),
                int(own[0]["mod_revision"]) if own else 0,
            )
        except (KeyError, ValueError) as error:
            raise LockError(f"etcd named no revision: {error!r}") from error
