"""Who creates a new MariaDB database, and which files an instance gives up."""

import base64
import tempfile
import time
import unittest
from pathlib import Path

from tests.utils.mariadb.instances import Etcd, Instance, QuietHandler, address, serve

FOUNDER, SECOND, THIRD = "2", "3", "4"
CREATING = "infinito-ha: no other instance holds data; creating a new database"
CREATED = "created a new database"
SEED_MODULE = "python3 -m infinito_elector.mariadb_seed"
NOTE_SECONDS = 120
DEADLINE_S = 30
ROUNDS = 3

FIXTURES = Path(__file__).with_name("fixtures")
STUBS = {
    "gosu": FIXTURES / "gosu_stub.sh",
    "python3": FIXTURES / "python3/real_request_stub.sh",
    "mbstream": FIXTURES / "mbstream_stub.sh",
    "mariadb-backup": FIXTURES / "logging_stub.sh",
    "docker-entrypoint.sh": FIXTURES / "docker_entrypoint/creating_stub.sh",
    "mariadb-admin": FIXTURES / "mariadb/admin_stub.sh",
    "mariadb": FIXTURES / "mariadb/stub.sh",
    "chown": FIXTURES / "succeeding_stub.sh",
    "flock": FIXTURES / "succeeding_stub.sh",
    "sleep": FIXTURES / "short_sleep_stub.sh",
}


def peer_handler(status):
    class Handler(QuietHandler):
        def answer(self):
            self.body()
            self.reply(status, b"seed\n")

    return Handler


def encoded(text):
    return base64.b64encode(text.encode()).decode()


def note(host):
    return encoded(f"/infinito/mariadb/empty/{host}")


class EntrypointCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.etcd = Etcd()
        self.port = self.serve("127.0.0.1", 0, self.etcd.handler()).server_address[1]

    def serve(self, host, port, handler):
        server = serve(host, port, handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def peer(self, host, status):
        self.serve(address(host), self.port, peer_handler(status))

    def instance(self, host, **env):
        instance = Instance(
            self.root,
            host,
            {
                "MARIADB_HA_BOOTSTRAP": "1" if host == FOUNDER else "0",
                "MARIADB_SEED_PORT": "4444",
                "ELECTOR_PEERS": f"{FOUNDER},{SECOND},{THIRD}",
                "ELECTOR_ETCD_ENDPOINTS": f"http://127.0.0.1:{self.port}",
                "ELECTOR_PORT": str(self.port),
                "ELECTOR_SEED_PORT": "4444",
                **env,
            },
            STUBS,
        )
        self.addCleanup(instance.stop)
        return instance

    def start(self, host, **env):
        return self.instance(host, **env).start()

    def wait_for(self, condition, *instances):
        end = time.monotonic() + DEADLINE_S
        while not condition():
            self.assertLess(
                time.monotonic(), end, [instance.log() for instance in instances]
            )
            time.sleep(0.05)

    def say_empty(self, *hosts):
        for host in hosts:
            _, lease = self.etcd.call("/v3/lease/grant", {"TTL": NOTE_SECONDS})
            self.etcd.call(
                "/v3/kv/put",
                {"key": note(host), "value": encoded(host), "lease": lease["ID"]},
            )

    def rounds(self, instance):
        line = "infinito-ha: no peer can donate a seed yet"
        seen = instance.log().count(line)
        self.wait_for(lambda: instance.log().count(line) >= seen + ROUNDS, instance)
        self.assertIsNone(instance.process.poll())

    def assert_waits_for(self, founder, *silent):
        line = f"infinito-ha: waiting for {', '.join(silent)}:"
        seen = founder.log().count(line)
        self.wait_for(lambda: founder.log().count(line) >= seen + ROUNDS, founder)
        self.assertIsNone(founder.process.poll())
        self.assertFalse(founder.called(CREATED))
        self.assertFalse(founder.holds("mysql"))

    def attached(self, instance, donor):
        return instance.called(f"{SEED_MODULE} attach {donor}")


class TestFounder(EntrypointCase):
    def test_a_first_install_creates_one_database_and_copies_it(self):
        founder = self.start(FOUNDER)
        self.assert_waits_for(founder, SECOND, THIRD)
        others = [self.start(SECOND), self.start(THIRD)]
        self.wait_for(lambda: founder.called(CREATED), founder, *others)
        self.assertIn(CREATING, founder.log())
        self.peer(FOUNDER, 202)
        self.wait_for(
            lambda: all(self.attached(other, FOUNDER) for other in others), *others
        )
        self.assertFalse(any(other.called(CREATED) for other in others))
        self.wait_for(lambda: not self.etcd.keys(), *others)

    def test_a_founder_with_a_lost_disk_copies_a_full_peer(self):
        self.peer(SECOND, 202)
        self.peer(THIRD, 202)
        founder = self.start(FOUNDER)
        self.wait_for(lambda: self.attached(founder, SECOND), founder)
        self.assertFalse(founder.called(CREATED))
        self.assertNotIn(CREATING, founder.log())

    def test_a_silent_peer_keeps_the_founder_waiting(self):
        founder = self.start(FOUNDER)
        self.assert_waits_for(founder, SECOND, THIRD)
        self.say_empty(SECOND)
        self.assert_waits_for(founder, THIRD)
        self.assertEqual(self.etcd.keys(), {note(SECOND)})

    def test_a_full_peer_that_cannot_donate_yet_keeps_the_founder_waiting(self):
        self.peer(SECOND, 409)
        founder = self.start(FOUNDER)
        self.assert_waits_for(founder, SECOND, THIRD)
        self.say_empty(THIRD)
        self.assert_waits_for(founder, SECOND)

    def test_only_a_word_given_after_the_question_counts(self):
        self.say_empty(SECOND, THIRD)
        founder = self.start(FOUNDER)
        self.assert_waits_for(founder, SECOND, THIRD)
        self.say_empty(SECOND, THIRD)
        self.wait_for(lambda: founder.called(CREATED), founder)

    def test_a_word_that_ran_out_does_not_count(self):
        founder = self.start(FOUNDER)
        self.assert_waits_for(founder, SECOND, THIRD)
        self.say_empty(SECOND)
        self.assert_waits_for(founder, THIRD)
        self.etcd.skip(NOTE_SECONDS)
        self.say_empty(THIRD)
        self.assert_waits_for(founder, SECOND)

    def test_an_unreachable_etcd_keeps_the_founder_waiting(self):
        founder = self.start(FOUNDER, ELECTOR_ETCD_ENDPOINTS="http://127.0.0.9:9")
        line = "infinito-ha: waiting for etcd:"
        self.wait_for(lambda: founder.log().count(line) >= ROUNDS, founder)
        self.assertFalse(founder.called(CREATED))

    def test_a_request_with_an_unknown_word_says_nothing_to_etcd(self):
        second = self.instance(SECOND)
        for words in (["diverge"], ["diverged", "7"], ["founder", "7", "8"]):
            with self.subTest(words=words):
                self.assertEqual(second.seed("request", *words), 64)
        self.assertFalse(self.etcd.keys())

    def test_a_request_that_breaks_stops_the_start(self):
        missing = str(self.root / "missing")
        second = self.start(SECOND, ELECTOR_REPLICATION_PASSWORD_FILE=missing)
        self.assertEqual(second.process.wait(DEADLINE_S), 1)
        self.assertNotIn("no peer can donate a seed yet", second.log())
        self.assertIn("asking for a seed broke off", second.log())

    def test_a_single_instance_creates_its_database(self):
        founder = self.start(FOUNDER, ELECTOR_PEERS=FOUNDER)
        self.wait_for(lambda: founder.called(CREATED), founder)
        self.assertIn(CREATING, founder.log())


class TestWordTakenBack(EntrypointCase):
    def assert_repeats_until_etcd_accepts(self, instance):
        withdraw = f"{SEED_MODULE} withdraw"
        self.wait_for(lambda: instance.commands().count(withdraw) >= ROUNDS, instance)
        self.assertTrue((instance.root / "answers").exists())
        self.assertEqual(self.etcd.keys(), {note(SECOND)})
        self.etcd.refused.clear()
        self.wait_for(lambda: not self.etcd.keys(), instance)

    def test_an_instance_with_data_repeats_it_until_etcd_accepts(self):
        self.say_empty(SECOND)
        self.etcd.refused.add("/v3/kv/deleterange")
        second = self.instance(SECOND)
        (second.datadir / "mysql").mkdir()
        self.assert_repeats_until_etcd_accepts(second.start())

    def test_an_instance_with_a_fresh_copy_repeats_it_until_etcd_accepts(self):
        self.etcd.refused.add("/v3/kv/deleterange")
        second = self.start(SECOND)
        self.wait_for(lambda: self.etcd.keys() == {note(SECOND)}, second)
        self.peer(FOUNDER, 202)
        self.wait_for(lambda: self.attached(second, FOUNDER), second)
        self.assert_repeats_until_etcd_accepts(second)


class TestFilesGivenUp(EntrypointCase):
    def test_a_diverged_copy_stays_until_a_donor_accepted(self):
        founder = self.instance(FOUNDER)
        (founder.datadir / "mysql").mkdir()
        rows = founder.datadir / "ibdata1"
        rows.write_text("rows")
        (founder.datadir / ".infinito-ha-reseed").touch()
        (founder.datadir / ".infinito-ha-ready").touch()
        founder.start()
        self.rounds(founder)
        self.say_empty(SECOND, THIRD)
        self.rounds(founder)
        self.assertEqual(rows.read_text(), "rows")  # nocheck: cache-read tempdir
        self.assertFalse(founder.holds(".infinito-ha-ready"))
        self.assertFalse(founder.called(CREATED))
        self.assertEqual(self.etcd.keys(), {note(SECOND), note(THIRD)})
        self.peer(SECOND, 202)
        self.wait_for(lambda: self.attached(founder, SECOND), founder)
        self.assertFalse(founder.holds("ibdata1"))

    def test_files_without_a_database_stop_the_start_and_are_named(self):
        self.peer(FOUNDER, 202)
        second = self.instance(SECOND)
        (second.datadir / "ibdata1").write_text("rows")
        (second.datadir / "shop").mkdir()
        (second.datadir / "two\nlines").touch()
        (second.datadir / ".infinito-ha-reseed").touch()
        second.start()
        self.assertEqual(second.process.wait(DEADLINE_S), 1)
        for name in ("ibdata1", "shop"):
            self.assertIn(name, second.log())
            self.assertTrue(second.holds(name))
        self.assertNotIn("two\nlines", second.log())
        self.assertFalse(second.called(f"{SEED_MODULE} request"))

    def test_the_marks_and_lost_found_are_no_files_of_a_database(self):
        self.peer(FOUNDER, 202)
        second = self.instance(SECOND)
        (second.datadir / "lost+found").mkdir()
        (second.datadir / ".infinito-ha-bootstrap").touch()
        second.start()
        self.wait_for(lambda: self.attached(second, FOUNDER), second)
        self.assertTrue(second.holds("lost+found"))
        self.assertFalse(second.holds(".infinito-ha-bootstrap"))


class TestBrokenOffCreation(EntrypointCase):
    def broken_off(self):
        founder = self.instance(FOUNDER)
        hangs = founder.root / "creation-hangs"
        hangs.touch()
        founder.start()
        self.assert_waits_for(founder, SECOND, THIRD)
        self.say_empty(SECOND, THIRD)
        self.wait_for(lambda: founder.holds("mysql/half"), founder)
        founder.stop()
        hangs.unlink()
        return founder

    def test_it_does_not_count_as_data_beside_a_full_peer(self):
        founder = self.broken_off()
        self.peer(SECOND, 202)
        founder.start()
        self.wait_for(lambda: self.attached(founder, SECOND), founder)
        self.assertFalse(founder.holds("mysql/half"))

    def test_it_is_created_anew_once_the_others_say_again_that_they_are_empty(self):
        founder = self.broken_off()
        founder.start()
        line = f"infinito-ha: waiting for {SECOND}, {THIRD}:"
        seen = founder.log().count(line)
        self.wait_for(lambda: founder.log().count(line) >= seen + ROUNDS, founder)
        self.say_empty(SECOND, THIRD)
        self.wait_for(lambda: not founder.holds("mysql/half"), founder)
        self.wait_for(lambda: founder.holds("mysql"), founder)

    def test_a_finished_creation_counts_as_data(self):
        founder = self.start(FOUNDER, ELECTOR_PEERS=FOUNDER)
        self.wait_for((founder.root / "answers").exists, founder)
        self.wait_for(
            lambda: not founder.holds(".infinito-ha-partial"),
            founder,
        )
        founder.stop()
        founder.calls.write_text("")
        (founder.root / "answers").unlink()
        founder.start()
        self.wait_for((founder.root / "answers").exists, founder)
        self.assertFalse(founder.called(CREATED))
        self.assertTrue(founder.holds("mysql"))


if __name__ == "__main__":
    unittest.main()
