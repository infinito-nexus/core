# covers: utils/roles/db/faults/__main__.py utils/roles/db/faults/clients.py utils/roles/db/faults/cluster.py utils/roles/db/faults/mariadb.py utils/roles/db/faults/own.py utils/roles/db/faults/postgres.py utils/roles/db/faults/records.py utils/roles/db/faults/rounds.py utils/roles/db/faults/setting.py utils/roles/db/faults/verdict.py
from __future__ import annotations

import itertools
import json
import shlex
import stat
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar

from utils.cache.files import read_text
from utils.failover.checker import CheckerRun, parse_checker_output
from utils.kubernetes.model import SERVICE_LABEL
from utils.kubernetes.servers import asks_names
from utils.kubernetes.status import (
    ENGINE_LABEL,
    HEALTHY,
    INSTANCE,
    INSTANCE_LABEL,
    WRITER_MARK,
)
from utils.roles.db.faults import cluster as cluster_module
from utils.roles.db.faults import records, rounds
from utils.roles.db.faults.__main__ import failed
from utils.roles.db.faults.clients import (
    ARRIVING,
    HELD,
    Client,
    cast,
    connection,
    manifests,
)
from utils.roles.db.faults.cluster import Cluster, RoundError
from utils.roles.db.faults.mariadb import MariadbCluster
from utils.roles.db.faults.postgres import PostgresCluster
from utils.roles.db.faults.records import Records, Sources
from utils.roles.db.faults.setting import (
    CHANGE,
    COPIES,
    FAULTS,
    LOSS,
    REPLICA,
    VOLUME,
    WRITER,
    Setting,
)
from utils.roles.db.faults.verdict import (
    cut_side,
    held_records,
    is_steady,
    late_writes,
    longest_gap_s,
    lost,
    moved_s,
    outage_s,
    pauses,
    waited_s,
)

FAULT = 10_000


def _run(acks: list[int], fails: list[int] | None = None, **fields: Any) -> CheckerRun:
    return CheckerRun(
        acks=dict(enumerate(acks, 1)),
        fails=dict(enumerate(fails or [], 1001)),
        **fields,
    )


def _failed(**fields: Any) -> bool:
    good = {
        "writes_again": True,
        "missing": [],
        "stuck": [],
        "waited_s": 40.0,
        "target_s": 150,
        "differ": [],
    }
    return failed({**good, **fields})


def _setting(sources: Sources, **choice: Any) -> Setting:
    shared = {
        "application": "web-app-a",
        "image": "engine:1",
        "port": 5432,
        "service": "entry",
        "scripts": {},
        "fault_command": "lab",
        "watch_seconds": 1,
        "direct": False,
        "targets": dict.fromkeys(set(FAULTS) - {LOSS}, 150),
    }
    return Setting(sources=sources, **{**shared, **choice})


def _clients(writer: str, stays: str, **choice: Any) -> list[Client]:
    usual = {"cut": False, "direct": False, "pairs": 1, "kinds": HELD}
    return cast(writer, stays, **{**usual, **choice})


class TestVerdict(unittest.TestCase):
    def test_the_outage_ends_with_the_write_after_the_last_pause(self) -> None:
        run = _run([9_800, 10_100, 40_000, 40_200, 44_000, 44_200])
        self.assertEqual([(10_100, 40_000), (40_200, 44_000)], pauses(run, FAULT))
        self.assertEqual(34.0, outage_s(run, FAULT))

    def test_the_new_writer_confirms_the_write_after_the_first_pause(self) -> None:
        run = _run([9_800, 40_000, 40_200, 90_000, 90_200])
        self.assertEqual(30.0, moved_s(run, FAULT))
        self.assertIsNone(moved_s(_run([9_800, 10_100, 10_300]), FAULT))

    def test_a_pause_before_the_fault_does_not_count(self) -> None:
        run = _run([1_000, 9_800, 10_100, 10_300])
        self.assertEqual(0.0, outage_s(run, FAULT))

    def test_a_short_gap_counts_for_a_planned_change(self) -> None:
        run = _run([1_000, 9_800, 10_100, 11_600, 11_800])
        self.assertEqual(1.5, longest_gap_s(run, FAULT))

    def test_the_last_client_of_the_proxy_to_work_sets_the_time(self) -> None:
        run = _run([9_800, 40_000, 40_200])
        held = {
            "held-next": {"open": 9_000, "closed": 18_000, "works": 41_000},
            "held-waiting": {"open": 9_000, "closed": 18_000, "works": 190_000},
            "direct-next": {"open": 9_000, "closed": 18_000, "works": 400_000},
        }

        def waited(*, planned: bool) -> float | None:
            return waited_s(run, held, FAULT, planned=planned, writer_gone=True)

        self.assertEqual(180.0, waited(planned=False))
        self.assertEqual(180.2, waited(planned=True))
        del held["held-waiting"]["works"]
        self.assertIsNone(waited(planned=False))

    def test_the_silence_before_a_connection_ends_counts(self) -> None:
        run = _run([9_800, 10_100, 14_000, 14_200])

        def waited(*, writer_gone: bool, **seen: int) -> float | None:
            held = {"held-one": {"open": 9_000, "works": 251_000, **seen}}
            return waited_s(run, held, FAULT, planned=True, writer_gone=writer_gone)

        silent = waited(writer_gone=True, asked=15_000, closed=250_000)
        self.assertEqual(236.0, silent)
        self.assertEqual(240.9, waited(writer_gone=True, closed=250_000))
        self.assertEqual(3.9, waited(writer_gone=False, closed=250_000))
        served = waited(writer_gone=True, asked=15_000, answered=15_100, closed=250_000)
        self.assertEqual(3.9, served)

    def test_a_new_proxy_beside_a_running_writer_counts_its_own_end_only(self) -> None:
        run = _run([9_800, *range(10_100, 40_000, 300)])
        held = {"held-one": {"open": 9_000, "closed": 33_000, "works": 33_200}}
        found = waited_s(run, held, FAULT, planned=True, writer_gone=True)
        self.assertEqual(0.3, found)

    def test_writes_that_never_come_back_have_no_time(self) -> None:
        self.assertIsNone(outage_s(_run([9_800]), FAULT))

    def test_writes_are_steady_after_a_while_without_a_failure(self) -> None:
        run = _run([9_800, 40_000, 40_200], [12_000])
        self.assertFalse(is_steady(run, FAULT, 41_000, 20_000))
        self.assertTrue(is_steady(run, FAULT, 60_000, 20_000))

    def test_a_new_failure_starts_the_wait_again(self) -> None:
        run = _run([9_800, 40_000, 40_200, 50_200], [50_000])
        self.assertFalse(is_steady(run, FAULT, 60_000, 20_000))

    def test_writes_that_stay_away_are_never_steady(self) -> None:
        self.assertFalse(is_steady(_run([9_800], [12_000]), FAULT, 90_000, 20_000))

    def test_a_write_beside_the_old_writer_counts_after_the_move_only(self) -> None:
        self.assertEqual(
            [2], late_writes(_run([15_000, 41_000, 80_000]), 40_000, 70_000)
        )

    def test_a_missing_write_is_named_once_the_client_read_back(self) -> None:
        run = _run([1, 2, 3], present={1, 3})
        self.assertIsNone(lost(run))
        run.done = True
        self.assertEqual([2], lost(run))

    def test_the_first_time_of_each_word_counts(self) -> None:
        text = "psql: error: closed\nopen 5\nclosed 7\nworks 9\nworks 11\nstart x 3\n"
        self.assertEqual({"open": 5, "closed": 7, "works": 9}, held_records(text))


class TestClients(unittest.TestCase):
    def _pods(self, **choice: Any) -> dict[str, dict[str, Any]]:
        clients = _clients("s1", "s2", **choice)
        login = {"username": "app", "password": "hunter-word"}
        target = connection("entry", 5432, login, "app")
        found = manifests(
            "web-app-a",
            "r1",
            "engine:1",
            clients,
            {"writer.sh": "w", "held.sh": "h"},
            {"proxy": target},
            60,
        )
        open_text = json.dumps([item for item in found if item["kind"] != "Secret"])
        self.assertNotIn("hunter-word", open_text)
        return {
            item["metadata"]["name"]: item["spec"]
            for item in found
            if item["kind"] == "Pod"
        }

    def test_only_the_client_of_the_cut_runs_beside_the_writer(self) -> None:
        places = {name: spec["nodeName"] for name, spec in self._pods(cut=True).items()}
        self.assertEqual("s1", places.pop("r1-cut"))
        self.assertEqual({"s2"}, set(places.values()))

    def test_a_client_asks_for_names_as_an_app_does(self) -> None:
        for spec in self._pods().values():
            self.assertEqual(asks_names(), spec["dnsConfig"])

    def test_the_held_connections_run_twice_to_compare(self) -> None:
        self.assertEqual(3, len(self._pods()))
        self.assertEqual(5, len(self._pods(direct=True)))

    def test_nobody_holds_a_connection_while_clients_keep_arriving(self) -> None:
        modes = {
            entry["value"]
            for spec in self._pods(pairs=2, kinds=(ARRIVING,)).values()
            for entry in spec["containers"][0]["env"]
            if entry["name"] == "MODE"
        }
        self.assertEqual({ARRIVING}, modes)

    def test_each_held_connection_writes_a_row_of_its_own(self) -> None:
        rows = [
            entry["value"]
            for spec in self._pods(pairs=3).values()
            for entry in spec["containers"][0]["env"]
            if entry["name"] == "RUN_ID"
        ]
        self.assertEqual(7, len(rows))
        self.assertEqual(7, len(set(rows)))

    def test_a_password_with_a_quote_reaches_the_client(self) -> None:
        login = {"username": "app", "password": "it's $(secret)"}
        words = shlex.split(connection("entry", 5432, login, "app"))
        self.assertIn("PASSWORD=it's $(secret)", words)


class TestCluster(unittest.TestCase):
    def _cluster(self) -> PostgresCluster:
        access = {"s1": "one", "s2": "two"}
        return PostgresCluster("kubectl", access, "svc-db-x", "main", "engine")

    def _answers(self, *answers: Any) -> Any:
        return mock.patch.object(
            cluster_module.subprocess, "run", side_effect=list(answers)
        )

    def test_the_next_server_answers_when_one_is_silent(self) -> None:
        good = subprocess.CompletedProcess([], 0, "fine", "")
        with self._answers(subprocess.TimeoutExpired("kubectl", 1), good) as run:
            self.assertEqual("fine", self._cluster().call("get", "node"))
        self.assertIn("two", run.call_args.args[0])

    def test_a_server_that_is_gone_is_not_asked(self) -> None:
        cluster = self._cluster()
        cluster.lost.add("s1")
        good = subprocess.CompletedProcess([], 0, "fine", "")
        with self._answers(good) as run:
            cluster.call("get", "node")
        self.assertIn("two", run.call_args.args[0])

    def test_a_refusal_everywhere_is_an_error(self) -> None:
        bad = subprocess.CompletedProcess([], 1, "", "no")
        with (
            self._answers(bad, bad),
            self.assertRaisesRegex(RoundError, "s1: no; s2: no"),
        ):
            self._cluster().call("get", "node")

    def test_a_proxy_that_ends_already_is_not_ended_again(self) -> None:
        pods = [
            {"metadata": {"name": "p1"}, "spec": {"nodeName": "s1"}},
            {
                "metadata": {"name": "p2", "deletionTimestamp": "now"},
                "spec": {"nodeName": "s2"},
            },
            {"metadata": {"name": "p3"}, "spec": {"nodeName": "s2"}},
        ]
        cluster = self._cluster()
        with (
            mock.patch.object(cluster, "own", return_value={"items": pods}),
            mock.patch.object(cluster, "call") as call,
        ):
            cluster.delete_proxy("s2")
        self.assertEqual(("delete", "pod", "p3"), call.call_args.args[:3])

    def test_an_instance_loses_its_own_volume_and_no_shared_one(self) -> None:
        for pod, own in (("main-1", "data-main-1"), ("main-1", "main-1")):
            claims = ["data-main-11", "programs", own]
            volumes = [
                {"persistentVolumeClaim": {"claimName": name}} for name in claims
            ]
            cluster = self._cluster()
            with (
                self.subTest(own),
                mock.patch.object(
                    cluster, "own", return_value={"spec": {"volumes": [{}, *volumes]}}
                ),
                mock.patch.object(cluster, "call") as call,
            ):
                cluster.take_volume(pod)
                gone = call.call_args_list[0].args
                self.assertEqual({own}, {*claims} & {*gone})

    def test_everything_that_is_not_back_is_named(self) -> None:
        ready = {"type": "Ready", "status": "Unknown"}
        reads = {
            "node": {
                "items": [
                    {"metadata": {"name": "s1"}, "status": {"conditions": [ready]}}
                ]
            },
            "daemonset": {
                "items": [
                    {
                        "metadata": {"name": "proxy"},
                        "status": {"numberReady": 2, "desiredNumberScheduled": 3},
                    }
                ]
            },
        }
        state = {
            "spec": {"instances": 3},
            "status": {"phase": HEALTHY, "readyInstances": 2},
        }
        cluster = self._cluster()
        with (
            mock.patch.object(
                cluster, "read", side_effect=lambda kind, *_: reads[kind]
            ),
            mock.patch.object(cluster, "state", return_value=state),
        ):
            self.assertEqual(3, len(cluster.gaps()))


class TestMariadb(unittest.TestCase):
    def setUp(self) -> None:
        self.cluster = MariadbCluster(
            "kubectl", {"s1": "one"}, "svc-db-x", "main", "mariadb"
        )
        self.pods = [
            _pod("main-0", "svc-db-x", "s1", **{SERVICE_LABEL: "main"}),
            _pod("main-1", "svc-db-x", "s2", **{SERVICE_LABEL: "main", **WRITER_MARK}),
            _pod("main-2", "svc-db-x", "s3", **{SERVICE_LABEL: "main"}),
            _pod("proxy-a", "svc-db-x", "s2", **{SERVICE_LABEL: "proxy"}),
        ]
        self.ready = 3
        self.answers: dict[str, str] = {}
        for name, stand_in in (("own", self._own), ("ask", self._ask)):
            patched = mock.patch.object(self.cluster, name, side_effect=stand_in)
            setattr(self, name, patched.start())
            self.addCleanup(patched.stop)

    def _own(self, kind: str, chosen: str) -> dict[str, Any]:
        if kind == "statefulset":
            counts = {"readyReplicas": self.ready, "updatedReplicas": 3}
            return {
                "metadata": {"generation": 1},
                "spec": {"replicas": 3},
                "status": {"observedGeneration": 1, **counts},
            }
        marks = dict(
            entry.split("=", 1) for entry in chosen.partition("=")[2].split(",")
        )
        return {
            "items": [
                pod
                for pod in self.pods
                if marks.items() <= pod["metadata"]["labels"].items()
            ]
        }

    def _ask(self, place: list[str], _given: str, *_command: str) -> str:
        return self.answers.get(place[0], "0")

    def test_the_label_names_the_writer(self) -> None:
        self.assertEqual(("main-1", "s2"), self.cluster.writer())
        self.assertEqual({"main-0": "s1", "main-2": "s3"}, self.cluster.replicas())

    def test_a_writer_that_ends_and_a_second_one_are_no_writer(self) -> None:
        self.pods[2]["metadata"]["labels"] |= WRITER_MARK
        with self.assertRaisesRegex(RoundError, "2 pods"):
            self.cluster.writer()
        self.pods[1]["metadata"]["deletionTimestamp"] = "now"
        self.assertEqual(("main-2", "s3"), self.cluster.writer())

    def test_a_replica_that_does_not_follow_keeps_the_cluster_from_whole(self) -> None:
        self.assertEqual([], self.cluster.engine_gaps())
        self.answers["main-2"] = "-1"
        self.assertEqual(1, len(self.cluster.engine_gaps()))
        self.ready = 2
        self.assertEqual(["2 of 3 instances"], self.cluster.engine_gaps())

    def test_a_replica_with_other_rows_is_named(self) -> None:
        self.assertEqual([], self.cluster.differing("app"))
        self.answers["main-0"] = "r1-writer 7 1"
        self.assertEqual(["main-0"], self.cluster.differing("app"))

    def test_only_plain_values_enter_a_statement(self) -> None:
        self.cluster.ask_instance("main-0", "app", "SELECT @run;", run="r-1")
        self.assertEqual("SET @run = 'r-1';\nSELECT @run;", self.ask.call_args.args[1])
        with self.assertRaisesRegex(RoundError, "no plain value"):
            self.cluster.ask_instance("main-0", "app", "SELECT @run;", run="r'1")


class TestRound(unittest.TestCase):
    REPLICAS: ClassVar = {"main-2": "s2", "main-3": "s3"}

    def setUp(self) -> None:
        self.cluster = mock.Mock(lost=set())
        self.cluster.name = "main"
        self.cluster.namespace = "svc-db-x"
        self.cluster.writer.return_value = ("main-1", "s1")
        self.cluster.replicas.return_value = self.REPLICAS
        self.cluster.PLACE = "DATABASE"
        self.cluster.UNIT = "bytes"
        self.cluster.falls_behind.side_effect = sorted
        self.cluster.behind.return_value = 4096
        self.cluster.differing.return_value = None
        self.cluster.read.return_value = {"items": []}
        self.cluster.call.return_value = ""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sources = Sources(Path(folder.name), "SELECT", "script", 5432, 8405)

    def _round(self, fault: str, **choice: Any) -> rounds.Round:
        setting = _setting(self.sources, **choice)
        return rounds.Round(self.cluster, setting, fault, "r1")

    def _actions(self, one: rounds.Round) -> list[list[str]]:
        with (
            mock.patch.object(rounds.subprocess, "run") as run,
            mock.patch.object(rounds.time, "sleep"),
            mock.patch.object(one, "start", return_value="app"),
            mock.patch.object(one, "warm"),
            mock.patch.object(one, "watch", side_effect=RoundError("broken")),
            self.assertRaisesRegex(RoundError, "broken"),
        ):
            one.run()
        return [call.args[0][1:] for call in run.call_args_list]

    def test_a_server_comes_back_when_a_round_breaks_off(self) -> None:
        self.assertEqual(
            [["cut", "s1"], ["kill", "s1"], ["join", "s1"], ["start", "s1"]],
            self._actions(self._round("dead")),
        )
        self.assertEqual(set(), self.cluster.lost)

    def test_only_the_logins_go_when_a_round_breaks_off(self) -> None:
        self._actions(self._round("dead"))
        verb, kinds, *_ = self.cluster.call.call_args.args
        self.assertEqual(("delete", "secret"), (verb, kinds))

    def test_the_logins_go_even_when_the_logs_cannot_be_read(self) -> None:
        one = self._round("dead")
        with (
            mock.patch.object(one, "measure", side_effect=RoundError("broken")),
            mock.patch.object(one.records, "logs", side_effect=OSError("disk full")),
            self.assertRaisesRegex(OSError, "disk full"),
        ):
            one.run()
        verb, kinds, *_ = self.cluster.call.call_args.args
        self.assertEqual(("delete", "secret"), (verb, kinds))

    def test_a_server_that_stays_away_keeps_no_other_one_away(self) -> None:
        one = self._round("two")
        self.cluster.lost = {"s1", "s2"}
        gone = subprocess.CalledProcessError(1, "lab")
        with (
            mock.patch.object(rounds.subprocess, "run", side_effect=[gone, None, None]),
            self.assertRaisesRegex(RoundError, "s1: "),
        ):
            one.bring_all_back()
        self.assertEqual({"s1"}, self.cluster.lost)

    def test_a_fault_may_hit_the_server_of_a_replica(self) -> None:
        self.assertEqual(
            [["freeze", "s2"], ["thaw", "s2"]],
            self._actions(self._round("hangs", hits="replica")),
        )

    def test_of_two_servers_the_one_of_the_replica_returns_first(self) -> None:
        killed = [["cut", "s1"], ["kill", "s1"], ["cut", "s2"], ["kill", "s2"]]
        back = [["join", "s2"], ["start", "s2"], ["join", "s1"], ["start", "s1"]]
        self.assertEqual([*killed, *back], self._actions(self._round("two")))

    def test_a_planned_change_runs_its_own_program(self) -> None:
        one = self._round("change", change="deploy 'the engine'")
        self.assertEqual([["the engine"]], self._actions(one))

    def test_the_proxy_that_ends_is_the_one_of_the_clients(self) -> None:
        one = self._round("proxy")
        one.clients = _clients("s1", "s3")
        one.cause("main-1", "app")
        self.cluster.delete_proxy.assert_called_once_with("s3")

    def test_a_client_gets_the_word_once_its_server_is_reached_again(self) -> None:
        one = self._round("cut")
        self.cluster.call.side_effect = [RoundError("502"), ""]
        with (
            mock.patch.object(rounds.time, "sleep"),
            mock.patch.object(one, "read_back") as read_back,
        ):
            one.finish(cut=True)
        read_back.assert_called_once_with(cut=True)

    def test_the_replicas_are_compared_once_nobody_writes_any_more(self) -> None:
        one = self._round("cut")
        self.cluster.places.return_value = {}
        writing, behind = {"writer", "cut"}, {"writer", "cut"}

        def tell(name: str, *_command: str) -> None:
            writing.discard(name)
            one.texts[name] = f"start r1-{name} 1\nack 1 9800\npresent 1\ndone\n"

        def follow(_seconds: int) -> float:
            behind.intersection_update(writing)
            return 1.0

        self.cluster.wait_whole.side_effect = follow
        self.cluster.differing.side_effect = lambda _database: sorted(behind)
        with (
            mock.patch.object(rounds.subprocess, "run"),
            mock.patch.object(one, "start", return_value="app"),
            mock.patch.object(one, "warm"),
            mock.patch.object(one, "watch"),
            mock.patch.object(one, "tell", side_effect=tell),
        ):
            self.assertEqual([], one.run()["differ"])

    def test_a_loss_is_counted_when_reading_back_needs_every_server(self) -> None:
        one = self._round("hangs")
        self.cluster.wait_whole.return_value = 1.0
        self.cluster.places.return_value = {}
        written = "start r1-writer 1\nack 1 9800\nack 2 9900\n"
        texts = iter([written, f"{written}present 1\ndone\n"])

        def read_back(**_side: bool) -> None:
            one.texts["writer"] = next(texts)

        with (
            mock.patch.object(rounds.subprocess, "run"),
            mock.patch.object(one, "start", return_value="app"),
            mock.patch.object(one, "warm"),
            mock.patch.object(one, "watch"),
            mock.patch.object(one, "read_back", side_effect=read_back),
        ):
            self.assertEqual([2], one.run()["missing"])
        kinds = self.cluster.call.call_args.args[1].split(",")
        self.assertLessEqual({"pod", "secret"}, set(kinds))

    def _broken_when_the_last_write_is(self, last: str) -> bool:
        one = self._round("dead", hits="replica")
        self.cluster.wait_whole.return_value = 1.0
        self.cluster.places.return_value = {}

        def read_back(**_side: bool) -> None:
            late = rounds.now_ms()
            one.texts["writer"] = (
                f"start r1-writer 1\nack 1 9800\nack 2 {late + 200}\n"
                f"fail 3 {late + 1400}\n{last} 4 {late + 2800}\n"
                "present 1\npresent 2\npresent 4\ndone\n"
            )

        with (
            mock.patch.object(rounds.subprocess, "run"),
            mock.patch.object(one, "start", return_value="app"),
            mock.patch.object(one, "warm"),
            mock.patch.object(one, "watch"),
            mock.patch.object(one, "read_back", side_effect=read_back),
        ):
            return failed(one.run())

    def test_writes_have_to_go_on_before_the_lost_server_is_back(self) -> None:
        self.assertTrue(self._broken_when_the_last_write_is("fail"))
        self.assertFalse(self._broken_when_the_last_write_is("ack"))

    def test_an_answer_that_needs_the_lost_server_back_comes_too_late(self) -> None:
        one = self._round("dead")
        self.cluster.wait_whole.return_value = 1.0
        self.cluster.places.return_value = {}
        waiting = "open 9000\nclosed 9500\n"
        one.texts = {
            "writer": "start r1-writer 1\nack 1 9800\n",
            "held-next": f"{waiting}works 9700\n",
        }
        logs = iter([waiting, f"{waiting}works {rounds.now_ms() + 90_000}\n"])

        def start(_node: str) -> str:
            one.clients = _clients("s1", "s3")
            return "app"

        def read_back(**_side: bool) -> None:
            one.texts["held-waiting"] = next(logs)

        with (
            mock.patch.object(rounds.subprocess, "run"),
            mock.patch.object(one, "start", side_effect=start),
            mock.patch.object(one, "warm"),
            mock.patch.object(one, "watch"),
            mock.patch.object(one, "read_back", side_effect=read_back),
        ):
            record = one.run()
        self.assertIn("works", record["held"]["held-waiting"])
        self.assertEqual(["held-waiting"], record["stuck"])

    def test_a_client_of_the_proxy_without_an_answer_is_stuck(self) -> None:
        one = self._round("two")
        one.clients = _clients("s1", "s3", direct=True)
        one.texts = {
            "held-next": "open 9000\nclosed 9500\nworks 80000\n",
            "held-waiting": "open 9000\nclosed 9500\n",
            "direct-next": "open 9000\nclosed 90000\n",
            "direct-waiting": "open 9000\n",
        }
        self.assertEqual(["held-waiting"], one.silent())
        one.texts["held-waiting"] = "open 9000\n"
        self.assertEqual(["held-waiting"], one.silent())
        one.texts["held-waiting"] = "open 9000\nclosed 9500\nworks 80000\n"
        self.assertEqual([], one.silent())

    def test_a_waiting_client_may_be_silent_while_its_writer_lives(self) -> None:
        quiet, closed = "open 9000\n", "open 9000\nclosed 9500\nworks 9900\n"
        for fault, hits, other, stays in (
            ("dead", REPLICA, quiet, True),
            ("dead", "writer", quiet, False),
            ("pod", "writer", quiet, False),
            (CHANGE, "writer", quiet, True),
            (CHANGE, "writer", closed, False),
        ):
            with self.subTest(fault=fault, hits=hits, other=other):
                one = self._round(fault, hits=hits)
                one.clients = _clients("s1", "s3")
                one.texts = {"held-next": other, "held-waiting": quiet}
                self.assertIs(stays, "held-waiting" not in one.silent())

    def test_a_client_that_hears_nothing_on_its_open_connection_is_stuck(self) -> None:
        one = self._round("hangs", hits=REPLICA)
        one.clients = _clients("s1", "s3", direct=True)
        one.texts = {
            "held-next": "open 9000\nasked 40000\n",
            "held-waiting": "open 9000\n",
            "direct-next": "open 9000\nasked 40000\n",
            "direct-waiting": "open 9000\n",
        }
        self.assertEqual(["held-next"], one.silent())
        one.texts["held-next"] += "answered 40100\n"
        self.assertEqual([], one.silent())
        one.texts["held-next"] += "closed 40200\n"
        self.assertEqual(["held-next"], one.silent())

    def test_a_second_pause_hides_no_write_beside_the_old_writer(self) -> None:
        cut = _run([9900, 85_000])
        other = _run([9900, 80_000, 80_200, 90_000])
        side = cut_side(cut, other, FAULT, 200_000)
        self.assertEqual(1, side["confirmed_after_the_move"])

    def test_only_a_fault_may_lose_confirmed_writes(self) -> None:
        for fault, hits, seconds in (
            ("move", WRITER, 0),
            ("proxy", WRITER, 0),
            (CHANGE, WRITER, 0),
            ("pod", WRITER, 10),
            ("all", WRITER, 10),
            (VOLUME, WRITER, 10),
            (VOLUME, REPLICA, 0),
            (COPIES, WRITER, 0),
        ):
            one = self._round(fault, may_lose_s=10, hits=hits)
            one.texts = {"writer": "start r1-writer 1\nack 1 9900\nack 2 10100\n"}
            with self.subTest(fault, hits=hits):
                self.assertEqual(seconds, one.counted(FAULT)["may_lose_s"])

    def test_only_the_last_writes_of_the_lost_writer_may_be_missing(self) -> None:
        moments = {1: 30_000, 2: 99_800, 3: 99_900, 4: 105_000, 5: 190_000, 6: 190_200}
        written = "".join(f"ack {seq} {at}\n" for seq, at in moments.items())
        for name, hits, missing, broken in (
            ("its last ones", "writer", {2, 3}, False),
            ("one from long before", "writer", {1}, True),
            ("the first one of the next writer", "writer", {4}, True),
            ("a later one of the next writer", "writer", {5}, True),
            ("the last ones of a writer that lives", REPLICA, {2, 3}, True),
        ):
            there = "".join(f"present {seq}\n" for seq in moments.keys() - missing)
            one = self._round("dead", hits=hits, may_lose_s=10)
            one.texts = {"writer": f"start r1-writer 1\n{written}{there}done\n"}
            with self.subTest(name):
                self.assertIs(broken, _failed(**one.counted(100_000)))

    def test_a_writer_that_is_cut_off_may_lose_what_it_took_after_it(self) -> None:
        alone = [9_700, *range(9_900, 19_900, 200)]
        cut = _run(alone, present={1}, done=True)
        side = cut_side(cut, _run([9_900, 30_000]), FAULT, 200_000)
        self.assertFalse(_failed(cut_side=side, may_lose_s=10))

    def test_a_replica_on_a_server_that_stays_falls_behind(self) -> None:
        one = self._round("dead", hits="replica", behind="script")
        self._actions(one)
        self.assertEqual("main-3", self.cluster.hold_back.call_args.args[0])
        self.assertEqual({"unit": "bytes", "main-3": 4096}, one.found["behind"])

    def test_a_round_whose_replica_has_everything_breaks_off(self) -> None:
        self.cluster.behind.side_effect = [1, 0]
        one = self._round("pod", behind="script")
        with (
            mock.patch.object(rounds.time, "sleep"),
            self.assertRaisesRegex(RoundError, "not every replica"),
        ):
            one.fall_behind(self.REPLICAS, "app")

    def test_the_volume_of_the_writer_or_of_a_replica_goes(self) -> None:
        for hits, pod in ((WRITER, "main-1"), (REPLICA, "main-2")):
            with self.subTest(hits):
                self._round(VOLUME, hits=hits).cause("main-1", "app")
                self.assertEqual(mock.call(pod), self.cluster.take_volume.call_args)

    def test_every_volume_but_the_one_of_the_writer_goes(self) -> None:
        self._round(COPIES).cause("main-1", "app")
        gone = [call.args[0] for call in self.cluster.take_volume.call_args_list]
        self.assertEqual(sorted(self.REPLICAS), gone)

    def test_a_writer_that_starts_anew_for_its_copies_ends_the_connections(
        self,
    ) -> None:
        setting = self._round(COPIES).setting
        for seen, ended in (({"works": 1}, False), ({"closed": 1}, True)):
            with self.subTest(seen):
                self.assertIs(ended, setting.takes_writer(COPIES, {"held": seen}))

    def test_the_word_to_ask_is_repeated_while_no_server_passes_it_on(self) -> None:
        one = self._round("two")
        one.clients = _clients("s1", "s3")
        self.cluster.call.side_effect = RoundError("no server answers")
        self.assertFalse(one.ask())
        self.cluster.call.side_effect = None
        self.assertTrue(one.ask())


def _pod(name: str, namespace: str, node: str, **labels: str) -> dict[str, Any]:
    running = {"containerID": f"containerd://id-{name}", "state": {"running": {}}}
    return {
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {"nodeName": node},
        "status": {"containerStatuses": [running]},
    }


class TestKeptRecords(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        instance = {ENGINE_LABEL: "main", INSTANCE_LABEL: INSTANCE}
        self.pods = {
            "svc-db-x": [
                _pod("main-1", "svc-db-x", "s1", **instance),
                _pod("main-2", "svc-db-x", "s2", **instance),
                _pod("proxy-a", "svc-db-x", "s2", **{SERVICE_LABEL: "proxy"}),
            ],
            "web-app-a": [_pod("r1-held-next", "web-app-a", "s2")],
        }
        self.cluster = mock.create_autospec(Cluster, instance=True)
        self.cluster.is_instance.side_effect = lambda labels: INSTANCE_LABEL in labels
        self.cluster.namespace = "svc-db-x"
        self.cluster.lost = {"s1"}
        self.cluster.name = "main"
        self.cluster.read.side_effect = lambda _kind, space, *_: {
            "items": self.pods[space.partition("=")[2]]
        }
        self.cluster.ask_instance.return_value = "sessions"
        self.cluster.ask.return_value = "exec said"
        self.cluster.call.side_effect = lambda verb, *_words, **_more: f"{verb} said"
        self.records = Records(
            self.cluster,
            Sources(Path(folder.name), "SELECT", "script", 5432, 8405),
            "lab --quick",
            "web-app-a",
            "infinito.nexus/test=r1",
            "r1",
        )

    def _files(self) -> dict[str, str]:
        folder = self.records.folder
        return {
            str(path.relative_to(folder)): read_text(str(path))
            for path in folder.glob("*/*")
        }

    def test_a_look_asks_every_server_that_is_left(self) -> None:
        done = subprocess.CompletedProcess([], 0, "sockets")
        with mock.patch.object(records.subprocess, "run", return_value=done) as run:
            self.records.keep("0030s", "app")
        found = self._files()
        self.assertEqual("sessions", found["0030s/instance-main-2.jsonl"])
        self.assertEqual("exec said", found["0030s/proxy-s2-proxy-a.txt"])
        self.assertEqual("sockets", found["0030s/server-s2.txt"])
        self.assertFalse([name for name in found if "s1" in name or "main-1" in name])
        self.assertEqual(["lab", "--quick", "run", "s2"], run.call_args.args[0][:4])
        self.assertIn("r1-held-next=id-r1-held-next", run.call_args.args[0])

    def test_only_the_one_who_runs_the_test_reads_the_records(self) -> None:
        kept = Path(self.records.sources.folder, "new", "records")
        self.records.sources = replace(self.records.sources, folder=kept)
        self.records.folder = kept / "r1"
        self.records.logs("2026-12-28T10:00:00Z")
        for folder in (kept, kept / "r1", kept / "r1/logs"):
            with self.subTest(folder.name):
                self.assertEqual(0o700, stat.S_IMODE(folder.stat().st_mode))

    def test_a_look_that_fails_ends_neither_the_others_nor_the_round(self) -> None:
        self.cluster.ask_instance.side_effect = RoundError("nobody there")
        silent = subprocess.TimeoutExpired("lab", 1)
        with mock.patch.object(records.subprocess, "run", side_effect=silent):
            self.records.keep("0030s", "app")
        found = self._files()
        self.assertIn("nobody there", found["0030s/instance-main-2.jsonl"])
        self.assertIn("no answer", found["0030s/server-s2.txt"])
        self.assertEqual("exec said", found["0030s/proxy-s2-proxy-a.txt"])

    def test_a_round_that_breaks_off_leaves_the_logs(self) -> None:
        one = rounds.Round(self.cluster, _setting(self.records.sources), "cut", "r1")
        with (
            mock.patch.object(one, "measure", side_effect=RoundError("broken")),
            self.assertRaisesRegex(RoundError, "broken"),
        ):
            one.run()
        self.assertEqual("logs said", self._files()["logs/r1-held-next.log"])

    def test_the_records_are_read_while_a_client_waits(self) -> None:
        setting = _setting(self.records.sources, watch_seconds=100)
        one = rounds.Round(self.cluster, setting, "cut", "r1")
        one.clients = _clients("s1", "s2", cut=True)
        one.texts = {
            "held-next": f"open {FAULT}\nclosed {FAULT + 8_000}\nworks 90000\n",
            "held-waiting": f"open {FAULT}\n",
        }
        clock = itertools.count(FAULT, 5_000)
        with (
            mock.patch.object(rounds, "now_ms", side_effect=lambda: next(clock)),
            mock.patch.object(rounds.time, "sleep"),
            mock.patch.object(one, "look"),
            mock.patch.object(one.records, "keep") as keep,
        ):
            one.watch(FAULT, "app")
            self.assertGreater(keep.call_count, 1)
            keep.reset_mock()
            one.texts["held-waiting"] += f"closed {FAULT + 8_000}\nworks 90000\n"
            one.watch(next(clock), "app")
            keep.assert_not_called()


class TestFailed(unittest.TestCase):
    def test_a_loss_counts_unless_the_test_caused_it(self) -> None:
        self.assertFalse(_failed())
        self.assertTrue(_failed(missing=[4]))
        self.assertTrue(_failed(missing=None))
        self.assertFalse(_failed(missing=[4], deleted_on_purpose=4))
        self.assertTrue(_failed(deleted_on_purpose=4))

    def test_an_engine_that_copies_later_may_lose_its_last_seconds(self) -> None:
        def lost(span: float, missing: list[int] | None = None) -> dict[str, Any]:
            return {"missing": missing or [4, 5], "missing_span_s": span}

        self.assertFalse(_failed(**lost(10.0), may_lose_s=10))
        self.assertTrue(_failed(**lost(10.1), may_lose_s=10))
        self.assertTrue(_failed(**lost(0.0), may_lose_s=0))
        self.assertTrue(_failed(missing=None, missing_span_s=0.0, may_lose_s=10))
        self.assertTrue(_failed(**lost(0.0), may_lose_s=10, deleted_on_purpose=4))
        beside = {"confirmed_after_the_move": 0, **lost(10.1)}
        self.assertTrue(_failed(cut_side=beside, may_lose_s=10))

    def test_a_write_confirmed_by_one_server_alone_counts(self) -> None:
        self.assertFalse(_failed(confirmed_with_two_gone=0))
        self.assertTrue(_failed(confirmed_with_two_gone=1))

    def test_a_write_beside_the_old_writer_after_the_move_counts(self) -> None:
        beside = {"missing": [], "confirmed_after_the_move": 0}
        self.assertFalse(_failed(cut_side=beside))
        beside["confirmed_after_the_move"] = 1
        self.assertTrue(_failed(cut_side=beside))

    def test_a_replica_with_other_rows_counts(self) -> None:
        self.assertTrue(_failed(differ=["main-2"]))
        self.assertFalse(_failed(differ=None))

    def test_a_client_that_gets_no_new_connection_counts(self) -> None:
        self.assertTrue(_failed(stuck=["held-waiting"]))

    def test_a_round_over_its_target_counts(self) -> None:
        self.assertFalse(_failed(waited_s=150.0))
        self.assertTrue(_failed(waited_s=150.1))
        self.assertTrue(_failed(waited_s=None))
        self.assertFalse(_failed(waited_s=900.0, target_s=None))


class TestRecords(unittest.TestCase):
    def test_the_client_of_the_swarm_test_is_understood(self) -> None:
        text = "start r1-writer 9000\nack 1 9800\nfail 2 11000\nack 3 41000\ndone\n"
        run = parse_checker_output(text)
        self.assertEqual("r1-writer", run.run_id)
        self.assertEqual(31.0, outage_s(run, FAULT))


if __name__ == "__main__":
    unittest.main()
