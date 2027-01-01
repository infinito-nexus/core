# covers: roles/sys-svc-engine/files/python/infinito_elector/mariadb_sealed.py
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
import unittest.mock as mock
from contextlib import closing
from pathlib import Path

from infinito_elector_src.lock import LockError, Note
from infinito_elector_src.mariadb import GtidPosition
from infinito_elector_src.mariadb_sealed import SealedMariaDBRole, StillOpenError
from infinito_elector_src.roles import ReseedRequired, RestartRequired, RoleError

from utils.cache.files import read_text

STATUS = {
    "Master_Host": "db-m1",
    "Slave_IO_Running": "Yes",
    "Slave_SQL_Running": "Yes",
    "Slave_SQL_Running_State": "Slave has read all relay log; waiting for more updates",
    "Using_Gtid": "Slave_Pos",
    "Gtid_IO_Pos": "0-101-7",
    "Seconds_Behind_Master": "0",
    "Last_IO_Errno": "0",
    "Last_SQL_Errno": "0",
    "Last_SQL_Error": "",
}
AFTER_A_RESTART = {
    "Slave_IO_Running": "No",
    "Slave_SQL_Running": "No",
    "Slave_SQL_Running_State": "",
    "Gtid_IO_Pos": "",
}


PROGRAMS = Path(__file__).parent / "fixtures"


class Server:
    """One MariaDB server: its replication, its positions and its relay log."""

    def __init__(self, applied: str = "0-101-7", **status: str) -> None:
        self.applied = applied
        self.wrote = ""
        self.sessions: dict[str, str] = {}
        self.gone: list[str] = []
        self.torn_at = float("inf")
        self.read_only = "ON"
        self.status = {**STATUS, **status} if status != {"none": "x"} else {}
        self.relay: list[str] = []
        self.waiting, self.confirmed = 0, 5
        self.statements: list[str] = []
        self.silent = False

    def listed(self, sql: str) -> str:
        """
        Args:
            sql: a question for the open sessions, each of which is idle.
        """
        table = "information_schema.PROCESSLIST (ID INT, USER TEXT, COMMAND TEXT)"
        row = "INSERT INTO information_schema.PROCESSLIST VALUES (?, ?, 'Sleep')"
        with closing(sqlite3.connect(":memory:")) as db:
            db.create_function("CONCAT", -1, lambda *words: "".join(map(str, words)))
            db.execute("ATTACH ':memory:' AS information_schema")
            db.execute(f"CREATE TABLE {table}")
            db.executemany(row, self.sessions.items())
            rows = db.execute(sql).fetchall()
        return "\n".join("\t".join(map(str, row)) for row in rows)

    def answer(self, sql: str) -> str:
        if self.silent:
            raise RoleError("no answer")
        if sql == "SHOW SLAVE STATUS":
            return "\n".join(f"{key}: {value}" for key, value in self.status.items())
        if sql == SealedMariaDBRole.QUERY_WAITING:
            return (
                f"Rpl_semi_sync_master_wait_sessions\t{self.waiting}\n"
                f"Rpl_semi_sync_master_yes_tx\t{self.confirmed}"
            )
        if sql == "SELECT @@GLOBAL.read_only":
            return self.read_only
        if sql == SealedMariaDBRole.QUERY_POSITION:
            return f"{self.applied};{self.wrote}"
        if sql == "SELECT @@GLOBAL.gtid_slave_pos":
            return self.applied
        if "information_schema.PROCESSLIST" in sql:
            return self.listed(sql)
        if sql.removeprefix("KILL ") in self.gone:
            raise RoleError("mariadb exited 1: ERROR 1094 (HY000) at line 1: Unknown")
        if sql.startswith("SELECT MASTER_GTID_WAIT"):
            reached = GtidPosition.parse(sql.split("'")[1]) <= GtidPosition.parse(
                self.applied
            )
            return "0" if reached else "-1"
        if sql.startswith("SHOW RELAYLOG EVENTS IN 'relay.1' "):
            *_, place, _word, count = sql.split()
            later = [
                event for event in self.relay if int(event.split("\t")[1]) >= int(place)
            ]
            if any(
                int(one.split("\t")[1]) >= self.torn_at for one in later[: int(count)]
            ):
                raise RoleError("mariadb exited 1: ERROR 1220 (HY000) at line 1: Wrong")
            return "\n".join(later[: int(count)])
        if sql.startswith("SHOW"):
            raise AssertionError(sql)
        if not sql.startswith("SELECT"):
            self.statements.append(sql)
        if self.status and sql in ("START SLAVE", "STOP SLAVE IO_THREAD"):
            is_started = sql == "START SLAVE"
            self.status["Slave_IO_Running"] = "Yes" if is_started else "No"
        return self.folder if "relay_log_basename" in sql else ""


class EmptyWord(Note):
    place = "a test"

    def __init__(self, given: int = 0) -> None:
        self.given = given
        self.now = 100

    def publish(self) -> None:
        self.now += 1
        self.given = self.now

    def withdraw(self) -> None:
        self.given = 0

    def revisions(self) -> tuple[int, int]:
        return self.now, self.given


class Case(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = self.folder = Path(tmp.name)
        (folder / "relay.index").write_text("./relay.1\n")
        self.servers = {
            host: Server(Master_Host="db-m1") for host in ("m1", "m2", "m3")
        }
        self.servers["m1"].status = {}
        for server in self.servers.values():
            server.folder = str(folder / "relay")
        self.words = {host: EmptyWord() for host in self.servers}
        self.found = {f"db-{host}": host for host in self.servers}
        self.own = self.servers["m2"]
        self.now = 0.0
        self.alone = folder / "alone"
        self.options = {
            "clock": lambda: self.now,
            "alone_marker": str(self.alone),
            "note": self.words.__getitem__,
            "host_id": "m2",
            "peers": ["m1", "m2", "m3"],
            "defaults_file": "/run/elector.cnf",
            "socket": "/run/mysqld.sock",
            "peer_address": "db-{}".format,
            "local_user": "mysql",
            "replication_user": "replication",
            "replication_password": "fixture",
        }
        self.role = SealedMariaDBRole(**self.options, run=self.run_sql)

    def run_sql(self, argv, stdin) -> str:
        host = self.found[argv[argv.index("-h") + 1]] if "-h" in argv else "m2"
        return self.servers[host].answer(stdin)

    def event(self, place: int, gtid: str) -> str:
        return f"relay.1\t{place}\tGtid\t101\t9\tBEGIN GTID {gtid}"


class TestRecover(Case):
    """MariaDB throws a relay log away when it starts to replicate by GTID."""

    def restarted(self, applied: str, *received: str) -> None:
        self.own.applied = applied
        self.own.status.update(AFTER_A_RESTART)
        self.own.relay = [
            "relay.1\t4\tFormat_desc\t102\t256\tServer ver: 13.1",
            *(self.event(300 + n * 100, gtid) for n, gtid in enumerate(received)),
        ]

    def test_received_writes_are_applied_from_the_first_missing_one(self) -> None:
        self.restarted("0-101-5", "0-101-4", "0-101-5", "0-101-6", "0-101-7")
        self.assertFalse(self.role.recover())
        self.assertEqual(
            self.own.statements,
            [
                (
                    "CHANGE MASTER TO MASTER_USE_GTID=no, RELAY_LOG_FILE='relay.1', "
                    "RELAY_LOG_POS=500"
                ),
                "START SLAVE SQL_THREAD",
            ],
        )

    def test_a_statement_of_many_lines_is_one_event(self) -> None:
        for breaks in ("\n", "\x0b", "\x85", "\u2028"):
            for look in (2, 2000):
                self.own.statements.clear()
                self.restarted("0-101-5", "0-101-6", "0-101-7")
                self.own.relay[1:1] = [
                    f"relay.1\t256\tQuery\t101\t9\tCREATE VIEW{breaks}v{breaks}",
                    "relay.1\t280\tStop\t101\t9\t",
                ]
                with (
                    self.subTest(breaks=breaks, look=look),
                    mock.patch(
                        "infinito_elector_src.mariadb_sealed.EVENTS_PER_LOOK", look
                    ),
                ):
                    self.assertFalse(self.role.recover())
                    self.assertIn("RELAY_LOG_POS=300", self.own.statements[0])

    def test_a_statement_that_is_no_utf_8_ends_nothing(self) -> None:
        self.restarted("0-101-5", "0-101-6")
        self.own.relay[1:1] = ["relay.1\t256\tQuery\t101\t9\tINSERT '\xff\r\n'"]
        said = {
            "SHOW SLAVE STATUS": self.own.answer("SHOW SLAVE STATUS"),
            "SELECT @@GLOBAL.gtid_slave_pos": self.own.applied,
            "SELECT @@GLOBAL.relay_log_basename": str(self.folder / "relay"),
            "SHOW RELAYLOG EVENTS": "\n".join(self.own.relay),
        }
        given = {
            "PATH": f"{PROGRAMS}{os.pathsep}{os.environ['PATH']}",
            "ANSWERS": str(self.folder / "answers.json"),
            "ASKED": str(self.folder / "asked.sql"),
        }
        Path(given["ANSWERS"]).write_text(json.dumps(said))
        with mock.patch.dict(os.environ, given):
            self.assertFalse(SealedMariaDBRole(**self.options).recover())
        self.assertIn("RELAY_LOG_POS=300", read_text(given["ASKED"]))

    def test_it_waits_until_all_of_them_are_applied(self) -> None:
        self.own.status.update(
            Using_Gtid="No",
            Slave_IO_Running="No",
            Gtid_IO_Pos="",
            Slave_SQL_Running_State="Reading event from the relay log",
        )
        self.assertFalse(self.role.recover())
        self.assertEqual(self.own.statements, [])
        self.own.status["Slave_SQL_Running_State"] = STATUS["Slave_SQL_Running_State"]
        self.assertTrue(self.role.recover())
        self.assertEqual(self.own.statements, ["STOP SLAVE", "RESET SLAVE ALL"])

    def test_nothing_missing_forgets_the_relay_log(self) -> None:
        self.restarted("0-101-7", "0-101-6", "0-101-7")
        self.assertTrue(self.role.recover())
        self.assertEqual(self.own.statements, ["STOP SLAVE", "RESET SLAVE ALL"])

    def test_a_log_that_a_crash_cut_off_counts_up_to_there(self) -> None:
        for whole in range(1, 9):
            received = [f"0-101-{number}" for number in range(4, 4 + whole)]
            for look in (2, 5, 2000):
                self.own.statements.clear()
                self.restarted("0-101-4", *received, "0-101-99")
                self.own.torn_at = 300 + 100 * whole
                patched = mock.patch(
                    "infinito_elector_src.mariadb_sealed.EVENTS_PER_LOOK", look
                )
                with self.subTest(whole=whole, look=look), patched:
                    self.assertEqual(self.role.recover(), whole == 1)
                    asked = "RELAY_LOG_POS=400" in " ".join(self.own.statements)
                    self.assertEqual(asked, whole > 1)

    def test_a_server_that_does_not_answer_is_no_end_of_the_log(self) -> None:
        self.restarted("0-101-5", "0-101-6")
        answer = self.own.answer

        def without_the_log(sql: str) -> str:
            if sql.startswith("SHOW RELAYLOG"):
                raise RoleError("mariadb: timed out")
            return answer(sql)

        self.own.answer = without_the_log
        with self.assertRaisesRegex(RoleError, "timed out"):
            self.role.recover()
        self.assertEqual(self.own.statements, [])

    def test_a_gap_is_never_applied(self) -> None:
        self.restarted("0-101-4", "0-101-6", "0-101-7")
        self.assertTrue(self.role.recover())
        self.assertNotIn("START SLAVE SQL_THREAD", self.own.statements)

    def test_a_write_that_cannot_be_applied_asks_for_a_new_copy(self) -> None:
        self.restarted("0-101-5", "0-101-6")
        self.own.status.update(Using_Gtid="No", Last_SQL_Errno="1062")
        with self.assertRaises(ReseedRequired):
            self.role.recover()

    def test_an_instance_without_replication_is_ready_at_once(self) -> None:
        self.own.status = {}
        self.assertTrue(self.role.recover())
        self.assertEqual(self.own.statements, [])


class TestRanking(Case):
    def test_a_peer_that_receives_from_somebody_else_is_not_ranked(self) -> None:
        self.assertEqual(set(self.role.peer_ranks()), {"m1"})

    def test_a_sealed_peer_is_ranked_by_what_it_received(self) -> None:
        self.servers["m3"].status.update(Slave_IO_Running="No", Gtid_IO_Pos="0-101-9")
        self.assertEqual(self.role.peer_ranks()["m3"].total, 9)

    def test_a_later_writer_outranks_a_higher_number(self) -> None:
        self.servers["m1"].applied = "0-1020-8"
        self.own.status["Gtid_IO_Pos"] = "0-1010-9"
        self.assertGreater(self.role.peer_ranks()["m1"], self.role.rank())

    def test_what_an_instance_wrote_itself_counts(self) -> None:
        self.own.status = {}
        for applied, wrote in (("0-1010-5", "0-1021-9"), ("0-1021-9", "")):
            with self.subTest(applied=applied, wrote=wrote):
                self.own.applied, self.own.wrote = applied, wrote
                self.assertEqual(self.role.rank().text, "0-1021-9")

    def test_a_peer_that_receives_from_this_instance_is_ranked(self) -> None:
        self.servers["m3"].status["Master_Host"] = "db-m2"
        self.assertIn("m3", self.role.peer_ranks())

    def test_a_peer_with_an_unread_relay_log_is_not_ranked(self) -> None:
        self.servers["m3"].status.update(AFTER_A_RESTART)
        self.assertNotIn("m3", self.role.peer_ranks())

    def test_a_peer_that_accepts_writes_stops_everything(self) -> None:
        self.servers["m1"].read_only = "OFF"
        with self.assertRaises(StillOpenError):
            self.role.peer_ranks()

    def test_a_silent_peer_is_not_ranked(self) -> None:
        self.servers["m1"].silent = True
        self.assertEqual(self.role.peer_ranks(), {})

    def test_a_silent_peer_does_not_hide_the_other(self) -> None:
        self.servers["m3"].status.update(Slave_IO_Running="No")
        self.servers["m1"].silent = True
        self.assertEqual(set(self.role.peer_ranks()), {"m3"})


class TestQuorum(Case):
    def test_one_ranked_peer_is_enough(self) -> None:
        self.assertTrue(self.role.may_lead({"m2": 7, "m3": 7}, 1))

    def test_alone_it_leads_only_after_every_peer_said_it_is_empty(self) -> None:
        self.words["m1"].publish()
        self.words["m3"].publish()
        self.assertFalse(self.role.may_lead({"m2": 7}, 1))
        self.words["m1"].publish()
        self.assertFalse(self.role.may_lead({"m2": 7}, 1))
        self.words["m3"].publish()
        self.assertTrue(self.role.may_lead({"m2": 7}, 1))

    def test_a_copy_may_take_longer_than_a_word_lives(self) -> None:
        self.role.may_lead({"m2": 7}, 1)
        self.words["m1"].publish()
        self.words["m3"].publish()
        self.words["m1"].publish()
        self.assertTrue(self.role.may_lead({"m2": 7}, 1))
        self.words["m1"].withdraw()
        self.assertTrue(self.role.may_lead({"m2": 7}, 1))
        self.assertFalse(self.role.may_lead({"m2": 7}, 2))

    def test_a_word_from_an_earlier_term_does_not_count(self) -> None:
        self.role.may_lead({"m2": 7}, 1)
        self.words["m1"].publish()
        self.words["m3"].publish()
        self.assertFalse(self.role.may_lead({"m2": 7}, 2))

    def test_an_unreachable_store_is_no_answer(self) -> None:
        def down() -> tuple[int, int]:
            raise LockError("unreachable")

        self.words["m1"].revisions = down
        with self.assertRaises(RoleError):
            self.role.may_lead({"m2": 7}, 1)


class TestTheOnlyCopy(Case):
    """No other instance holds a copy of this one."""

    def test_it_is_alone_only_beside_peers_it_cannot_rank(self) -> None:
        self.assertTrue(self.role.is_alone({"m2": 7}))
        self.assertFalse(self.role.is_alone({"m2": 7, "m3": 7}))
        single = SealedMariaDBRole(**{**self.options, "peers": ["m2"]})
        self.assertFalse(single.is_alone({"m2": 7}))

    def test_a_copy_starts_behind_the_writes_of_an_earlier_term(self) -> None:
        self.own.status = {}
        self.own.applied, self.own.wrote = "0-1010-5", "0-1021-9"
        self.assertIsNone(self.role.donor_kind())
        self.role.offer_copy()
        self.assertEqual(
            self.own.statements,
            ["STOP SLAVE", "RESET SLAVE ALL", "SET GLOBAL gtid_slave_pos = '0-1021-9'"],
        )
        self.assertEqual("writer", self.role.donor_kind())
        self.role.offer_copy()
        self.assertEqual(3, len(self.own.statements))

    def test_it_offers_none_once_it_opens_or_leaves(self) -> None:
        for leave in (self.role.become_read_only, self.role.become_writer):
            with self.subTest(leave=leave.__name__):
                self.own.status = {}
                self.role.offer_copy()
                leave()
                self.assertIsNone(self.role.donor_kind())

    def stuck(self, seconds: int) -> bool:
        """
        Args:
            seconds: how long a write waits already.
        """
        self.assertFalse(self.role.is_abandoned())
        self.own.waiting = 1
        self.now += seconds
        return self.role.is_abandoned()

    def test_a_write_waits_for_nobody_when_all_the_others_are_empty(self) -> None:
        self.assertFalse(self.stuck(60))
        self.words["m1"].publish()
        self.assertFalse(self.role.is_abandoned())
        self.assertFalse(self.alone.exists())
        self.words["m3"].publish()
        self.words["m1"].publish()
        self.assertTrue(self.role.is_abandoned())
        self.assertTrue(self.alone.exists())

    def test_the_instance_that_receives_its_copy_is_empty_too(self) -> None:
        self.role.receiver = lambda: "m1"
        self.assertFalse(self.stuck(60))
        self.words["m3"].publish()
        self.assertTrue(self.role.is_abandoned())

    def test_a_short_wait_or_a_later_confirmation_asks_nobody(self) -> None:
        for word in self.words.values():
            word.revisions = mock.Mock(side_effect=AssertionError)
        self.assertFalse(self.stuck(5))
        self.now += 6
        self.own.confirmed += 1
        self.assertFalse(self.role.is_abandoned())
        self.now += 60
        self.own.waiting = 0
        self.assertFalse(self.role.is_abandoned())

    def test_without_an_answer_it_goes_on(self) -> None:
        self.words["m1"].revisions = mock.Mock(side_effect=LockError("unreachable"))
        self.assertFalse(self.stuck(60))
        self.own.silent = True
        self.assertFalse(self.role.is_abandoned())


class TestSeal(Case):
    def test_it_stops_receiving_once(self) -> None:
        self.role.seal()
        self.role.seal()
        self.assertEqual(self.own.statements, ["STOP SLAVE IO_THREAD"])

    def test_it_stops_again_when_a_deploy_started_the_replication(self) -> None:
        self.role.seal()
        self.own.answer("START SLAVE")
        self.own.statements.clear()
        self.role.follow("m3")
        self.assertEqual(self.own.statements[0], "STOP SLAVE IO_THREAD")

    def test_received_writes_that_are_not_applied_are_seen(self) -> None:
        self.own.status["Gtid_IO_Pos"] = "0-101-9"
        self.assertFalse(self.role.has_applied())
        self.own.applied = "0-101-9"
        self.assertTrue(self.role.has_applied())

    def test_a_stopped_applier_is_no_end_of_the_log(self) -> None:
        self.own.status.update(Gtid_IO_Pos="0-101-9", Slave_SQL_Running="No")
        with self.assertRaises(RoleError):
            self.role.has_applied()


class TestFollow(Case):
    def test_it_changes_the_writer_only_after_it_applied_everything(self) -> None:
        self.own.status["Gtid_IO_Pos"] = "0-101-9"
        self.role.follow("m3")
        self.assertEqual(self.own.statements, ["STOP SLAVE IO_THREAD"])
        self.own.applied = "0-101-9"
        self.role.follow("m3")
        self.assertIn("MASTER_HOST='db-m3'", self.own.statements[-2])
        self.assertEqual(self.own.statements[-1], "START SLAVE")

    def test_it_goes_on_behind_what_it_wrote_itself(self) -> None:
        self.own.status = {}
        self.own.applied, self.own.wrote = "0-1010-5", "0-1021-9"
        self.role.follow("m3")
        self.assertIn("SET GLOBAL gtid_slave_pos = '0-1021-9'", self.own.statements)

    def test_an_unknown_answer_leaves_no_replica_unsealed(self) -> None:
        answer = self.own.answer

        def without_an_answer(sql: str) -> str:
            said = answer(sql)
            if sql == "START SLAVE":
                raise RoleError("mariadb: timed out")
            return said

        self.own.answer = without_an_answer
        with self.assertRaises(RoleError):
            self.role.follow("m3")
        self.own.statements.clear()
        self.role.seal()
        self.assertEqual(self.own.statements, ["STOP SLAVE IO_THREAD"])

    def test_it_stays_with_the_writer_it_follows(self) -> None:
        self.role.follow("m1")
        self.own.statements.clear()
        self.role.follow("m1")
        self.assertEqual(self.own.statements, [])

    def test_a_write_that_cannot_be_applied_is_never_given_up(self) -> None:
        self.own.status.update(Gtid_IO_Pos="0-101-9", Last_SQL_Errno="1062")
        with self.assertRaises(ReseedRequired):
            self.role.follow("m3")
        self.assertEqual(self.own.statements, ["STOP SLAVE IO_THREAD"])

    def test_a_former_writer_starts_anew_before_it_follows(self) -> None:
        self.role.rank()
        self.role.become_writer()
        with self.assertRaises(RestartRequired):
            self.role.follow("m3")

    def test_a_changed_password_is_read_again(self) -> None:
        self.role.follow("m1")
        self.own.status["Last_IO_Errno"] = "1045"
        self.role.watch()
        self.own.statements.clear()
        self.role.follow("m1")
        self.assertIn("MASTER_HOST='db-m1'", " ".join(self.own.statements))

    def test_a_follower_that_cannot_apply_asks_for_a_new_copy(self) -> None:
        self.role.follow("m1")
        self.own.status["Last_SQL_Errno"] = "1062"
        with self.assertRaises(ReseedRequired):
            self.role.watch()


class TestWriter(Case):
    def test_a_relay_log_without_the_received_writes_opens_nothing(self) -> None:
        self.own.status["Gtid_IO_Pos"] = "0-101-9"
        self.assertEqual(self.role.rank().total, 9)
        with self.assertRaises(RoleError):
            self.role.become_writer()
        self.assertNotIn("SET GLOBAL read_only = 0", self.own.statements)
        self.assertEqual(self.role.rank().total, 7)

    def test_it_confirms_only_with_a_replica_before_it_opens(self) -> None:
        self.role.rank()
        self.role.become_writer()
        self.assertEqual(
            self.own.statements[-2:],
            [
                "SET GLOBAL rpl_semi_sync_master_enabled = 1",
                "SET GLOBAL read_only = 0",
            ],
        )

    def server_id(self, host: str, term: int) -> int:
        """
        Args:
            host: the instance that opens.
            term: the term of its lease.

        Returns:
            The id its server gets.
        """
        self.servers["m2"] = self.own = Server(Gtid_IO_Pos="0-101-7")
        role = SealedMariaDBRole(**{**self.options, "host_id": host}, run=self.run_sql)
        role.rank()
        role.begin_term(term)
        role.become_writer()
        (said,) = [one for one in self.own.statements if "server_id" in one]
        self.assertLess(
            self.own.statements.index(said),
            self.own.statements.index("SET GLOBAL read_only = 0"),
        )
        return int(said.rpartition("= ")[2])

    def test_no_two_openings_share_a_server_id(self) -> None:
        found = [
            self.server_id(host, term) for term in range(1, 30) for host in self.servers
        ]
        self.assertEqual(found, sorted(set(found)))

    def test_an_instance_knows_the_term_of_its_newest_write(self) -> None:
        for given in ("", "0-102-7"):
            self.own.applied = self.own.status["Gtid_IO_Pos"] = given
            self.assertEqual(self.role.last_term(), 0)
        for host, term in (("m1", 1), ("m3", 41)):
            with self.subTest(host=host, term=term):
                newest = f"0-{self.server_id(host, term)}-9"
                self.own.status["Gtid_IO_Pos"] = newest
                self.assertEqual(self.role.last_term(), term)

    def test_no_session_from_before_can_write(self) -> None:
        writing = {"11": "", "12": "app", "14": "MYSQL", "15": "a\x0bb"}
        harmless = {
            "1": "system user",
            "2": "event_scheduler",
            "7": "mysql",
            "8": "replication",
        }
        self.own.sessions = {**writing, "13": "app", **harmless}
        self.own.gone = ["13"]
        self.role.rank()
        self.role.become_writer()
        said = self.own.statements
        opened = said.index("SET GLOBAL read_only = 0")
        ended = [sql for sql in said[:opened] if sql.startswith("KILL ")]
        self.assertEqual(ended, [f"KILL {session}" for session in writing])

    def test_a_former_writer_refuses_administrators_too(self) -> None:
        self.role.become_read_only()
        self.assertEqual(self.own.statements, ["SET GLOBAL read_only = 1"])
        self.role.rank()
        self.role.become_writer()
        self.role.become_read_only()
        self.assertIn("NO_ADMIN", self.own.statements[-1])

    def test_a_follower_that_lags_is_not_current(self) -> None:
        self.assertTrue(self.role.is_current())
        for name, value in (
            ("Seconds_Behind_Master", "12"),
            ("Slave_IO_Running", "Connecting"),
            ("Slave_SQL_Running", "No"),
        ):
            with self.subTest(name=name):
                self.own.status[name], kept = value, self.own.status[name]
                self.assertFalse(self.role.is_current())
                self.own.status[name] = kept


if __name__ == "__main__":
    unittest.main()
