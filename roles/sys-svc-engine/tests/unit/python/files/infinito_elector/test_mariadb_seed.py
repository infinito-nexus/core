from __future__ import annotations

import argparse
import contextlib
import io
import json
import socket
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from infinito_elector_src.lock import LockError
from infinito_elector_src.mariadb import MariaDBRole
from infinito_elector_src.mariadb_sealed import SealedMariaDBRole
from infinito_elector_src.mariadb_seed import (
    ASK_AGAIN_EXIT_CODE,
    EVERY_PEER_EMPTY_EXIT_CODE,
    Donor,
    backup_argv,
    is_alone,
    main,
    own_address,
    request_seed,
    seed_position,
    token,
    verify,
    withdraw_note,
    without_donor,
)

SECRET = b"seed-secret"
PEER = "10.0.9.7"
DONOR = "m1"


def _request(host: str = "m3", stamp: int = 1000, donor: str = DONOR, **extra) -> bytes:
    return json.dumps(
        {
            "host": host,
            "address": PEER,
            "stamp": stamp,
            "token": token(SECRET, host, donor, PEER, stamp),
            **extra,
        }
    ).encode()


class FakeProcess:
    def __init__(self, argv, **kwargs) -> None:
        self.argv = argv
        self.kwargs = kwargs
        self.stdout = self
        self.done = False

    def poll(self):
        return 0 if self.done else None

    def close(self) -> None:
        return

    def kill(self) -> None:
        self.done = True

    def wait(self) -> int:
        return -9


class FakeRole:
    def __init__(self, kind: str | None) -> None:
        self.kind = kind

    def donor_kind(self) -> str | None:
        return self.kind


class TestToken(unittest.TestCase):
    def test_a_fresh_signed_request_names_its_address(self) -> None:
        self.assertEqual(verify(SECRET, json.loads(_request()), 1030, DONOR), PEER)

    def test_a_stale_request_is_refused(self) -> None:
        self.assertIsNone(verify(SECRET, json.loads(_request()), 1061, DONOR))

    def test_a_wrong_secret_is_refused(self) -> None:
        self.assertIsNone(verify(b"other", json.loads(_request()), 1000, DONOR))

    def test_a_malformed_request_is_refused(self) -> None:
        self.assertIsNone(verify(SECRET, ["m3"], 1000, DONOR))
        request = json.loads(_request())
        del request["address"]
        self.assertIsNone(verify(SECRET, request, 1000, DONOR))

    def test_a_changed_address_breaks_the_signature(self) -> None:
        request = {**json.loads(_request()), "address": "10.0.9.66"}
        self.assertIsNone(verify(SECRET, request, 1000, DONOR))

    def test_a_token_outside_ascii_is_refused(self) -> None:
        request = {**json.loads(_request()), "token": "é"}
        self.assertIsNone(verify(SECRET, request, 1000, DONOR))

    def test_a_token_for_donor_a_is_refused_by_donor_b(self) -> None:
        request = json.loads(_request(donor="m1"))
        self.assertEqual(verify(SECRET, request, 1000, "m1"), PEER)
        self.assertIsNone(verify(SECRET, request, 1000, "m2"))


class TestDonor(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory()
        self.secret_file = Path(self.scratch.name) / "secret"
        self.secret_file.write_bytes(SECRET + b"\n")
        self.started: list[FakeProcess] = []

    def tearDown(self) -> None:
        self.scratch.cleanup()

    def _donor(self, kind: str | None, pausing: bool = True) -> Donor:
        def popen(argv, **kwargs):
            process = FakeProcess(argv, **kwargs)
            self.started.append(process)
            return process

        return Donor(
            host_id=DONOR,
            role=FakeRole(kind),
            secret_file=str(self.secret_file),
            seed_port=4444,
            seed_relay="/opt/db-elector/seed_relay.py",
            user="mysql",
            socket="/run/mysqld/mysqld.sock",
            pausing=pausing,
            popen=popen,
            clock=lambda: 1000.0,
        )

    def test_a_replica_streams_its_backup_to_the_signed_address(self) -> None:
        self.assertEqual(self._donor("replica").handle(_request()), 202)
        backup, relay = self.started
        self.assertIn("--slave-info", backup.argv)
        self.assertEqual(relay.argv[2:5], ["send", PEER, "4444"])
        self.assertIs(relay.kwargs["stdin"], backup)

    def test_only_a_replica_that_is_not_sealed_pauses_for_its_copy(self) -> None:
        pauses = []
        for kind, pausing in (("replica", True), ("replica", False), ("writer", True)):
            self.started.clear()
            self._donor(kind, pausing).handle(_request())
            pauses.append("--safe-slave-backup" in self.started[0].argv)
        self.assertEqual([True, False, False], pauses)

    def test_a_second_request_waits_for_the_running_stream(self) -> None:
        donor = self._donor("replica")
        donor.handle(_request(stamp=1000))
        self.assertEqual(donor.handle(_request(stamp=1001)), 409)
        for process in self.started:
            process.done = True
        self.assertEqual(donor.handle(_request(stamp=1001)), 202)

    def test_the_receiver_is_known_as_long_as_its_copy_runs(self) -> None:
        donor = self._donor("writer")
        self.assertIsNone(donor.receiver())
        donor.handle(_request())
        self.assertEqual("m3", donor.receiver())
        self.started[1].done = True
        self.assertIsNone(donor.receiver())

    def test_a_backup_that_waits_after_its_relay_ended_is_ended(self) -> None:
        donor = self._donor("replica")
        donor.handle(_request(stamp=1000))
        backup, relay = self.started
        relay.done = True
        self.assertEqual(donor.handle(_request(stamp=1001)), 202)
        self.assertTrue(backup.done)
        self.assertEqual(len(self.started), 4)

    def test_a_request_that_started_a_stream_cannot_be_replayed(self) -> None:
        donor = self._donor("replica")
        self.assertEqual(donor.handle(_request()), 202)
        for process in self.started:
            process.done = True
        self.assertEqual(donor.handle(_request()), 403)
        self.assertEqual(len(self.started), 2)

    def test_the_writer_declines_a_replica_only_request(self) -> None:
        self.assertEqual(self._donor("writer").handle(_request(replica_only=True)), 409)
        self.assertEqual(self._donor("writer").handle(_request()), 202)

    def test_an_unhealthy_instance_never_donates(self) -> None:
        self.assertEqual(self._donor(None).handle(_request()), 409)
        self.assertEqual(self.started, [])

    def test_a_token_minted_for_another_donor_is_forbidden(self) -> None:
        self.assertEqual(self._donor("replica").handle(_request(donor="m2")), 403)
        self.assertEqual(self.started, [])

    def test_an_unsigned_request_is_forbidden(self) -> None:
        self.assertEqual(self._donor("replica").handle(b'{"host": "m3"}'), 403)
        self.assertEqual(self._donor("replica").handle(b"{"), 400)


class TestOwnAddress(unittest.TestCase):
    def test_the_own_address_is_the_one_the_peer_sees_without_a_balancer(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as peer:
            port = peer.getsockname()[1]
            with socket.create_connection(("127.0.0.1", port)):
                connection, seen = peer.accept()
                connection.close()
            self.assertEqual(own_address("127.0.0.1", port), seen[0])

    def test_a_name_without_an_address_has_no_own_address(self) -> None:
        self.assertIsNone(own_address("peer.invalid", 8008))


class TestRequest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = unittest.mock.patch(f"{request_seed.__module__}.own_address")
        self.own_address = patcher.start()
        self.own_address.return_value = PEER
        self.addCleanup(patcher.stop)

    def test_replicas_are_asked_before_the_writer(self) -> None:
        asked: list[tuple[str, bool]] = []

        def post(url: str, body: bytes) -> int:
            replica_only = json.loads(body)["replica_only"]
            asked.append((url, replica_only))
            return (
                202 if url.startswith("http://mariadb-m1") and not replica_only else 409
            )

        donor = request_seed(
            host_id="m3",
            peers=["m1", "m2", "m3"],
            address=lambda host: f"mariadb-{host}",
            port=8008,
            secret=SECRET,
            post=post,
            clock=lambda: 1000.0,
        )
        self.assertEqual(donor, "m1")
        self.assertEqual(
            asked,
            [
                ("http://mariadb-m1:8008/seed", True),
                ("http://mariadb-m2:8008/seed", True),
                ("http://mariadb-m1:8008/seed", False),
            ],
        )

    def test_each_donor_gets_a_token_valid_only_for_itself(self) -> None:
        bodies: dict[str, dict] = {}

        def post(url: str, body: bytes) -> int:
            bodies[url.split("//", 1)[1].split(":", 1)[0]] = json.loads(body)
            return 409

        request_seed(
            host_id="m3",
            peers=["m1", "m2", "m3"],
            address=str,
            port=8008,
            secret=SECRET,
            post=post,
            clock=lambda: 1000.0,
        )
        self.assertNotEqual(bodies["m1"]["token"], bodies["m2"]["token"])
        self.assertEqual(verify(SECRET, bodies["m1"], 1000, "m1"), PEER)
        self.assertIsNone(verify(SECRET, bodies["m1"], 1000, "m2"))
        self.assertEqual(verify(SECRET, bodies["m2"], 1000, "m2"), PEER)

    def test_a_peer_without_an_address_is_not_asked(self) -> None:
        self.own_address.side_effect = lambda host, _port: (
            None if host == "m1" else PEER
        )
        asked: list[str] = []

        def post(url: str, _body: bytes) -> int:
            asked.append(url)
            return 202

        donor = request_seed(
            host_id="m3",
            peers=["m1", "m2", "m3"],
            address=str,
            port=8008,
            secret=SECRET,
            post=post,
        )
        self.assertEqual(donor, "m2")
        self.assertEqual(asked, ["http://m2:8008/seed"])

    def test_no_donor_returns_none(self) -> None:
        self.assertIsNone(
            request_seed(
                host_id="m3",
                peers=["m3"],
                address=str,
                port=1,
                secret=SECRET,
                post=lambda *_: 202,
            )
        )


PEERS = ("m1", "m2", "m3")


class FakeStore:
    """The "I am empty" keys of every host.

    Args:
        revision: the revision of the store now.
        written: host id to the revision that wrote its key.
    """

    def __init__(self, revision: int, **written: int) -> None:
        self.revision = revision
        self.written = written
        self.down = False
        self.refuses_words = False


class FakeNote:
    place = "etcd"

    def __init__(self, store: FakeStore, host: str) -> None:
        self.store = store
        self.host = host

    def publish(self) -> None:
        if self.store.refuses_words:
            raise LockError("refused")
        self._up().revision += 1
        self.store.written[self.host] = self.store.revision

    def withdraw(self) -> None:
        self._up().written.pop(self.host, None)

    def revisions(self) -> tuple[int, int]:
        return self._up().revision, self.store.written.get(self.host, 0)

    def _up(self) -> FakeStore:
        if self.store.down:
            raise LockError("down")
        return self.store


class TestWithoutDonor(unittest.TestCase):
    def settle(self, store, **changed):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = without_donor(
                note=lambda host: FakeNote(store, host),
                **{
                    "host_id": "m1",
                    "peers": PEERS,
                    "founder": True,
                    "sealed": False,
                    **changed,
                },
            )
        return code, stdout.getvalue(), stderr.getvalue()

    def test_an_empty_instance_says_so_and_asks_again(self) -> None:
        store = FakeStore(10)
        self.assertEqual(
            self.settle(store, founder=False, host_id="m2"),
            (ASK_AGAIN_EXIT_CODE, "", ""),
        )
        self.assertEqual(store.written, {"m2": 11})

    def test_only_the_founder_may_create_when_all_are_empty(self) -> None:
        store = FakeStore(10, m2=9, m3=10)
        self.assertEqual(
            self.settle(store, asked_at=8), (EVERY_PEER_EMPTY_EXIT_CODE, "", "")
        )
        self.assertEqual(self.settle(store, founder=False)[0], ASK_AGAIN_EXIT_CODE)

    def test_the_founder_names_every_silent_peer(self) -> None:
        code, _, log = self.settle(FakeStore(10, m2=9), asked_at=8)
        self.assertEqual(code, ASK_AGAIN_EXIT_CODE)
        self.assertIn("waiting for m3:", log)
        self.assertIn("waiting for m2, m3:", self.settle(FakeStore(10))[2])

    def test_a_word_from_before_the_question_does_not_count(self) -> None:
        store = FakeStore(10, m2=8, m3=9)
        self.assertEqual(self.settle(store)[:2], (ASK_AGAIN_EXIT_CODE, "10\n"))
        self.assertIn("waiting for m2:", self.settle(store, asked_at=8)[2])

    def test_a_waiting_founder_keeps_its_question(self) -> None:
        self.assertEqual(
            self.settle(FakeStore(10), asked_at=8)[:2], (ASK_AGAIN_EXIT_CODE, "8\n")
        )

    def test_a_waiting_founder_says_that_it_is_empty_to_a_sealed_writer(self) -> None:
        for sealed, own in ((True, {"m1": 11}), (False, {})):
            with self.subTest(sealed=sealed):
                store = FakeStore(10, m2=9)
                self.settle(store, asked_at=8, sealed=sealed)
                self.assertEqual(store.written, {"m2": 9, **own})

    def test_a_founder_whose_word_is_refused_keeps_its_question(self) -> None:
        store = FakeStore(10, m2=9)
        store.refuses_words = True
        self.assertEqual(
            self.settle(store, asked_at=8, sealed=True)[:2],
            (ASK_AGAIN_EXIT_CODE, "8\n"),
        )

    def test_a_founder_that_creates_says_no_new_word(self) -> None:
        store = FakeStore(10, m2=9, m3=10)
        self.settle(store, asked_at=8, sealed=True)
        self.assertNotIn("m1", store.written)

    def test_only_the_role_of_a_sealed_writer_gets_the_word_of_the_founder(
        self,
    ) -> None:
        config = "infinito_elector_src.config"
        for kind, words in ((SealedMariaDBRole, {"m1"}), (MariaDBRole, set())):
            store = FakeStore(10)
            role = unittest.mock.NonCallableMock(spec=kind, peers=PEERS)
            args = argparse.Namespace(
                host_id="m1",
                peer_addresses=None,
                port=1,
                replication_password_file=__file__,
            )
            with (
                self.subTest(kind.__name__),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
                unittest.mock.patch(f"{config}.parse_args", return_value=args),
                unittest.mock.patch(f"{config}.build_role", return_value=role),
                unittest.mock.patch(
                    f"{config}.build_note",
                    side_effect=lambda _, host, store=store: FakeNote(store, host),
                ),
                unittest.mock.patch(
                    "infinito_elector_src.mariadb_seed.request_seed", return_value=None
                ),
            ):
                self.assertEqual(main(["request", "founder"]), ASK_AGAIN_EXIT_CODE)
                self.assertEqual(set(store.written), words)

    def test_a_rebuilt_store_gets_a_new_question(self) -> None:
        store = FakeStore(3, m2=2, m3=3)
        self.assertEqual(
            self.settle(store, asked_at=900)[:2], (ASK_AGAIN_EXIT_CODE, "3\n")
        )

    def test_an_unreachable_store_creates_nothing_and_drops_the_question(self) -> None:
        store = FakeStore(10, m2=9, m3=10)
        store.down = True
        code, question, log = self.settle(store, asked_at=8)
        self.assertEqual((code, question), (ASK_AGAIN_EXIT_CODE, ""))
        self.assertIn("waiting for etcd", log)

    def test_a_single_instance_needs_no_store(self) -> None:
        store = FakeStore(10)
        store.down = True
        self.assertEqual(
            self.settle(store, peers=("m1",))[0], EVERY_PEER_EMPTY_EXIT_CODE
        )


class TestIsAlone(unittest.TestCase):
    def test_only_a_word_of_every_peer_after_the_question_counts(self) -> None:
        for later, wanted in ((("m2", "m3"), True), (("m2",), False), ((), False)):
            store = FakeStore(10, m2=9, m3=10)

            def wait(_seconds: float, store=store, later=later) -> None:
                for host in later:
                    FakeNote(store, host).publish()

            with self.subTest(later=later):
                found = is_alone(
                    PEERS[1:], lambda host, store=store: FakeNote(store, host), wait
                )
                self.assertEqual(wanted, found)

    def test_an_unreachable_store_is_no_answer(self) -> None:
        store = FakeStore(10)
        store.down = True
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(
                is_alone(PEERS[1:], lambda host: FakeNote(store, host), lambda _: None)
            )


class TestWithdrawNote(unittest.TestCase):
    def withdraw(self, store) -> tuple[int, str]:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = withdraw_note(lambda host: FakeNote(store, host), "m2")
        return code, stderr.getvalue()

    def test_only_the_own_word_is_taken_back(self) -> None:
        store = FakeStore(10, m2=9, m3=10)
        self.assertEqual(self.withdraw(store), (0, ""))
        self.assertEqual(store.written, {"m3": 10})

    def test_a_refusal_is_reported(self) -> None:
        store = FakeStore(10, m2=9)
        store.down = True
        code, log = self.withdraw(store)
        self.assertEqual(code, 1)
        self.assertIn("may stand", log)


class TestSeedPosition(unittest.TestCase):
    def test_reads_the_gtid_field(self) -> None:
        with tempfile.NamedTemporaryFile("w", delete=False) as info:
            info.write("mariadb-bin.000003\t385\t0-7-42\n")
        self.assertEqual(seed_position(info.name), "0-7-42")
        Path(info.name).unlink()

    def test_backup_of_a_writer_records_no_slave_info(self) -> None:
        self.assertNotIn(
            "--slave-info", backup_argv("mysql", "/s", replica=False, pausing=True)
        )


if __name__ == "__main__":
    unittest.main()
