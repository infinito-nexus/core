from __future__ import annotations

import copy
import unittest
import unittest.mock as mock
from argparse import Namespace
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit

from infinito_elector_src import config
from infinito_elector_src.config import build_note
from infinito_elector_src.kubernetes import (
    ENGINE_ROLE_LABEL,
    KubernetesLeaseLock,
    LeaseNote,
    WriterLabel,
    api_transport,
)
from infinito_elector_src.lock import LockError

from utils.kubernetes.model import ROLE_LABEL, SERVICE_LABEL
from utils.kubernetes.status import WRITER_MARK
from utils.roles.db.cluster.election import rights
from utils.roles.db.cluster.instances import instance_names
from utils.roles.db.mariadb_cluster import empty_notes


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


class LeasesServer:
    """An API server that stores Leases by name and counts every write."""

    def __init__(self) -> None:
        self.leases: dict[str, dict] = {}
        self.version = 100
        self.refuse = 0

    def _store(self, body: dict) -> dict:
        self.version += 1
        lease = copy.deepcopy(body)
        lease["metadata"]["resourceVersion"] = str(self.version)
        self.leases[lease["metadata"]["name"]] = lease
        return copy.deepcopy(lease)

    def __call__(self, method: str, path: str, body: dict | None):
        if self.refuse:
            return self.refuse, {}
        name = path.rpartition("/leases")[2].strip("/")
        if method == "GET" and not name:
            items = [copy.deepcopy(lease) for lease in self.leases.values()]
            return 200, {
                "metadata": {"resourceVersion": str(self.version)},
                "items": items,
            }
        if method == "GET":
            held = self.leases.get(name)
            return (404, {}) if held is None else (200, copy.deepcopy(held))
        known = self.leases.get(body["metadata"]["name"], {"metadata": {}})
        if known["metadata"].get("resourceVersion") != body["metadata"].get(
            "resourceVersion"
        ):
            return 409, {}
        return 200, self._store(body)


class TestNote(unittest.TestCase):
    def setUp(self) -> None:
        self.server = LeasesServer()
        self.a, self.b = (self.note(host) for host in ("a", "b"))

    def note(self, host: str) -> LeaseNote:
        return LeaseNote(self.server, "svc-db", f"db-writer-empty-{host}", host)

    def test_nobody_gave_a_word_yet(self) -> None:
        self.assertEqual(self.a.revisions(), (100, 0))

    def test_a_word_is_newer_than_the_question_before_it(self) -> None:
        asked, _given = self.a.revisions()
        self.b.publish()
        self.a.publish()
        now, given = self.a.revisions()
        self.assertGreater(given, asked)
        self.assertGreaterEqual(now, given)

    def test_a_word_given_before_the_question_is_not_newer(self) -> None:
        self.a.publish()
        asked, _given = self.a.revisions()
        self.assertLessEqual(self.a.revisions()[1], asked)
        self.a.publish()
        self.assertGreater(self.a.revisions()[1], asked)

    def test_a_restarted_instance_gives_and_takes_back_the_word(self) -> None:
        self.a.publish()
        self.note("a").publish()
        self.assertGreater(self.a.revisions()[1], 0)
        self.note("a").withdraw()
        self.assertEqual(self.a.revisions()[1], 0)

    def test_the_word_of_one_instance_is_not_that_of_another(self) -> None:
        self.a.publish()
        self.assertEqual(self.b.revisions()[1], 0)

    def test_nothing_to_take_back_writes_nothing(self) -> None:
        self.a.withdraw()
        self.assertEqual(self.server.leases, {})

    def test_a_refusal_is_never_an_answer(self) -> None:
        self.server.refuse = 403
        for call in (self.a.publish, self.a.withdraw, self.a.revisions):
            with self.subTest(call=call.__name__), self.assertRaises(LockError):
                call()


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

    def test_every_taking_has_a_higher_term(self) -> None:
        terms = []
        for lock in (self.a, self.b, self.b, self.a, self.a):
            self.assertTrue(lock.acquire())
            self.assertTrue(lock.renew())
            terms.append(lock.term)
            self.clock.now += 5
            lock.release()
        self.assertEqual(terms, sorted(set(terms)))

    def test_a_holder_that_ran_out_takes_it_in_a_new_term(self) -> None:
        self.a.acquire()
        again = self.lock("a")
        self.assertFalse(again.acquire())
        self.clock.now = 15
        self.assertTrue(again.acquire())
        self.assertGreater(again.term, self.a.term)

    def test_a_new_lease_does_not_count_from_the_start(self) -> None:
        self.assertTrue(self.a.acquire(41))
        self.assertEqual(self.a.term, 42)
        self.a.release()
        self.assertTrue(self.b.acquire(7))
        self.assertEqual(self.b.term, 43)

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
        self.assertEqual({ENGINE_ROLE_LABEL: server.labels["b"]}, WRITER_MARK)
        label.withdraw()
        self.assertEqual(server.labels, {"a": None, "b": None})

    def test_a_deleted_pod_is_no_error(self) -> None:
        WriterLabel(PodServer(), "svc-db", "app=db", "gone").withdraw()

    def test_a_refused_patch_is_an_error(self) -> None:
        label = WriterLabel(lambda *_: (403, {}), "svc-db", "app=db", "a")
        with self.assertRaisesRegex(LockError, "403"):
            label.withdraw()


class GuardedServer:
    """
    An API server that knows the account of the instances only.

    Attributes:
        rules: what the account may do.
        used: each verb of each rule somebody needed.
    """

    VERBS: ClassVar[dict[str, str]] = {
        "POST": "create",
        "PUT": "update",
        "PATCH": "patch",
    }

    def __init__(self, rules: list[dict]) -> None:
        self.rules = rules
        self.used: set[tuple[int, str]] = set()
        self.leases = LeasesServer()

    def __call__(self, method: str, path: str, body: dict | None):
        _, _, place = urlsplit(path).path.partition("/namespaces/")
        _, resource, *name = place.split("/")
        verb = self.VERBS.get(method, "get" if name else "list")
        granting = {
            (number, verb)
            for number, rule in enumerate(self.rules)
            if resource in rule["resources"]
            and verb in rule["verbs"]
            and {*name} <= {*rule.get("resourceNames", name)}
        }
        self.used |= granting
        if not granting:
            return 403, {}
        if resource == "leases":
            return self.leases(method, path, body)
        return 200, {"items": [{"metadata": {"name": "db-1"}}]}


class TestAccount(unittest.TestCase):
    def _use(self, server: GuardedServer, noted: bool) -> None:
        for host in instance_names("db", 3):
            lock = KubernetesLeaseLock(server, "svc-db", "db", host)
            self.assertTrue(lock.acquire())
            self.assertTrue(lock.renew())
            label = WriterLabel(server, "svc-db", "app=db", host)
            label.announce()
            label.withdraw()
            lock.release()
            if noted:
                args = Namespace(lock="kubernetes", namespace="svc-db", lease="db")
                with mock.patch.object(config, "build_transport", return_value=server):
                    note = build_note(args, host)
                note.publish()
                note.revisions()
                note.withdraw()

    def test_it_may_do_what_the_program_asks_for_and_nothing_else(self) -> None:
        for notes in ([], empty_notes("db", 3)):
            with self.subTest(notes=notes):
                _, role, _ = rights("svc-db", "db", 3, notes)
                server = GuardedServer(role["rules"])
                self._use(server, bool(notes))
                granted = {
                    (number, verb)
                    for number, rule in enumerate(role["rules"])
                    for verb in rule["verbs"]
                }
                self.assertEqual(granted, server.used)
                named = {
                    name
                    for rule in role["rules"]
                    if "leases" in rule["resources"]
                    for name in rule.get("resourceNames", ())
                }
                self.assertEqual({*server.leases.leases}, named)


class TestTransport(unittest.TestCase):
    def test_plain_http_is_refused(self) -> None:
        with self.assertRaisesRegex(LockError, "not https"):
            api_transport("http://api", "/token", "/ca")


if __name__ == "__main__":
    unittest.main()
