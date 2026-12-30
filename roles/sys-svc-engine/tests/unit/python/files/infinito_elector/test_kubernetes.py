from __future__ import annotations

import copy
import unittest
from urllib.parse import parse_qs, urlsplit

from infinito_elector_src.kubernetes import (
    ENGINE_ROLE_LABEL,
    KubernetesLeaseLock,
    WriterLabel,
    api_transport,
)
from infinito_elector_src.lock import LockError

from utils.kubernetes.model import ROLE_LABEL, SERVICE_LABEL


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class LeaseServer:
    """An API server that stores one Lease and refuses a stale write."""

    def __init__(self) -> None:
        self.lease: dict | None = None
        self.version = 0
        self.down = False
        self.lose_reply = False

    def _store(self, body: dict) -> dict:
        self.version += 1
        self.lease = copy.deepcopy(body)
        self.lease["metadata"]["resourceVersion"] = str(self.version)
        return copy.deepcopy(self.lease)

    def __call__(self, method: str, path: str, body: dict | None):
        if self.down:
            raise LockError("unreachable")
        if method == "GET":
            return (404, {}) if self.lease is None else (200, copy.deepcopy(self.lease))
        if method == "POST":
            if self.lease is not None:
                return 409, {}
            return 201, self._store(body)
        if self.lease["metadata"]["resourceVersion"] != body["metadata"].get(
            "resourceVersion"
        ):
            return 409, {}
        stored = self._store(body)
        if self.lose_reply:
            self.lose_reply = False
            raise LockError("timed out")
        return 200, stored


class TestLease(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        self.server = LeaseServer()
        self.a, self.b = (self.lock(name) for name in ("a", "b"))

    def lock(self, identity: str) -> KubernetesLeaseLock:
        return KubernetesLeaseLock(
            self.server, "svc-db", "db-writer", identity, ttl=15, clock=self.clock
        )

    def test_one_of_two_gets_a_free_lease(self) -> None:
        self.assertIsNone(self.a.holder())
        self.assertTrue(self.a.acquire())
        self.assertFalse(self.b.acquire())
        self.assertEqual(self.b.holder(), "a")

    def test_two_that_read_the_same_free_lease_cannot_both_win(self) -> None:
        self.a.acquire()
        self.a.release()
        seen = self.b._read()
        self.assertTrue(self.a.acquire())
        self.assertIsNone(self.b._write(seen, "b"))

    def test_a_silent_holder_expires_after_the_lease_duration(self) -> None:
        self.a.acquire()
        self.assertEqual(self.b.holder(), "a")
        self.clock.now = 14
        self.assertFalse(self.b.acquire())
        self.clock.now = 15
        self.assertTrue(self.b.acquire())
        self.assertFalse(self.a.renew())

    def test_a_renewing_holder_never_expires(self) -> None:
        self.a.acquire()
        for now in range(0, 60, 10):
            self.clock.now = now
            self.assertTrue(self.a.renew())
            self.assertEqual(self.b.holder(), "a")

    def test_a_wrong_renew_time_moves_nothing(self) -> None:
        self.a.acquire()
        self.server.lease["spec"]["renewTime"] = "1970-01-01T00:00:00.000000Z"
        self.assertEqual(self.b.holder(), "a")
        self.assertFalse(self.b.acquire())

    def test_a_restarted_instance_waits_the_full_duration(self) -> None:
        self.a.acquire()
        self.clock.now = 100
        late = self.lock("c")
        self.assertFalse(late.acquire())
        self.clock.now = 115
        self.assertTrue(late.acquire())

    def test_an_unreachable_server_is_not_a_lost_lease(self) -> None:
        self.a.acquire()
        self.server.down = True
        with self.assertRaises(LockError):
            self.a.renew()
        self.server.down = False
        self.assertTrue(self.a.renew())

    def test_a_renewal_whose_answer_was_lost_is_picked_up(self) -> None:
        self.a.acquire()
        self.server.lose_reply = True
        with self.assertRaises(LockError):
            self.a.renew()
        self.assertTrue(self.a.renew())

    def test_release_frees_it_at_once(self) -> None:
        self.a.acquire()
        self.a.release()
        self.assertIsNone(self.b.holder())
        self.assertTrue(self.b.acquire())
        self.assertFalse(self.a.renew())

    def test_transitions_count_changes_of_the_holder(self) -> None:
        self.a.acquire()
        self.a.renew()
        self.assertEqual(self.server.lease["spec"]["leaseTransitions"], 1)
        self.a.release()
        self.b.acquire()
        self.assertEqual(self.server.lease["spec"]["leaseTransitions"], 2)

    def test_a_refused_read_is_an_error(self) -> None:
        lock = KubernetesLeaseLock(
            lambda *_: (403, {}), "ns", "name", "a", ttl=15, clock=self.clock
        )
        with self.assertRaisesRegex(LockError, "403"):
            lock.holder()


class PodServer:
    def __init__(self, **labels: str | None) -> None:
        self.labels = dict(labels)

    def __call__(self, method: str, path: str, body: dict | None):
        parts = urlsplit(path)
        if method == "GET":
            selector = parse_qs(parts.query)["labelSelector"][0]
            assert selector == f"app=db,{ENGINE_ROLE_LABEL}=writer"
            return 200, {
                "items": [
                    {"metadata": {"name": name}}
                    for name, value in self.labels.items()
                    if value == "writer"
                ]
            }
        name = parts.path.rsplit("/", 1)[-1]
        if name not in self.labels:
            return 404, {}
        self.labels[name] = body["metadata"]["labels"][ENGINE_ROLE_LABEL]
        return 200, {}


class TestWriterLabel(unittest.TestCase):
    def test_it_never_touches_a_label_the_workloads_select(self) -> None:
        self.assertNotIn(ENGINE_ROLE_LABEL, (ROLE_LABEL, SERVICE_LABEL))

    def test_the_label_moves_to_the_winner(self) -> None:
        server = PodServer(a="writer", b=None)
        label = WriterLabel(server, "svc-db", "app=db", "b")
        label.announce()
        label.announce()
        self.assertEqual(server.labels, {"a": None, "b": "writer"})
        label.withdraw()
        self.assertEqual(server.labels, {"a": None, "b": None})

    def test_a_deleted_pod_is_no_error(self) -> None:
        WriterLabel(PodServer(), "svc-db", "app=db", "gone").withdraw()

    def test_a_refused_patch_is_an_error(self) -> None:
        label = WriterLabel(lambda *_: (403, {}), "svc-db", "app=db", "a")
        with self.assertRaisesRegex(LockError, "403"):
            label.withdraw()


class TestTransport(unittest.TestCase):
    def test_plain_http_is_refused(self) -> None:
        with self.assertRaisesRegex(LockError, "not https"):
            api_transport("http://api", "/token", "/ca")


if __name__ == "__main__":
    unittest.main()
