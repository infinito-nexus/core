# covers: roles/svc-bkp-kubernetes-2-local/files/** utils/kubernetes/** utils/recovery/** roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/_*.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/**

from __future__ import annotations

import gzip
import shutil
import time
import unittest

from utils.kubernetes.backup.generation import LOST
from utils.kubernetes.backup.replay import FRESH, REPLACED
from utils.kubernetes.status import SIGN_IN_SUFFIX
from utils.recovery import manifest

from ._case import QUIET
from ._engine import BOARD, NOTES, EngineCase, MariaDBCase


class TestCentralBackup(EngineCase, unittest.TestCase):
    def test_every_database_is_dumped_and_no_instance_is_copied(self) -> None:
        generation = self.generation()
        document = manifest.read(generation)
        dumps = {
            f"{BOARD}/{self.KEY}_board": "board",
            f"{NOTES}/{self.KEY}_notes": "notes",
        }
        self.assertEqual({*document["volumes"]}, {*dumps, f"{BOARD}/uploads"})
        for what, name in dumps.items():
            path = generation / what / "sql" / f"{name}.backup.sql.gz"
            with self.subTest(what=what), gzip.open(path, "rt") as dump:
                self.assertEqual(dump.readline().strip(), "first")
        self.assertEqual(
            {what for what in document["left_out"] if what.startswith(self.ENGINE)},
            {f"{self.ENGINE}/{name}" for name in ("instance-1", "instance-2")}
            | {f"{self.ENGINE}/{self.KEY}_{self.OPERATED}"},
        )
        self.assertFalse(
            [call for call in self.calls() if f"mount {self.ENGINE}" in call]
        )

    def test_an_app_stands_still_while_its_database_is_dumped(self) -> None:
        self.generation()
        calls = self.calls()
        order = [
            calls.index(call)
            for call in (
                f"scale {BOARD}/board 0",
                "dump board",
                f"scale {BOARD}/board 1",
            )
        ]
        self.assertEqual(order, sorted(order))
        self.assert_everything_runs()

    def test_a_database_no_app_has_is_dumped_with_the_engine(self) -> None:
        self.give_database("left-behind", "somebody")
        generation = self.generation()
        self.assertIn(
            f"{self.ENGINE}/{self.KEY}_left-behind",
            manifest.read(generation)["volumes"],
        )

    def test_the_database_of_an_app_that_cannot_be_saved_is_dumped(self) -> None:
        cluster = self.read_cluster()
        del cluster[NOTES]
        self.write_cluster(cluster)
        generation = self.generation()
        self.assertIn(
            f"{self.ENGINE}/{self.KEY}_notes", manifest.read(generation)["volumes"]
        )

    def test_an_engine_without_a_writer_fails_each_database_by_name(self) -> None:
        for instances in (
            {"instance-1": "replica", "instance-2": "replica"},
            {"instance-1": "primary", "instance-2": "primary"},
        ):
            with self.subTest(instances=instances):
                self.change(self.ENGINE, instances=instances)
                code, said = self.back_up()
                self.assertEqual(code, 1)
                for what in (
                    f"{BOARD}/{self.KEY}_board",
                    f"{NOTES}/{self.KEY}_notes",
                    f"{self.ENGINE}/{self.KEY}",
                ):
                    self.assertRegex(said, f"FAILED {what}: .* writers")
                self.assertIn(f"saved {BOARD}/uploads", said)
                self.assert_everything_runs()
                time.sleep(1)

    def test_the_new_writer_is_asked_when_the_old_one_is_lost(self) -> None:
        self.change(self.ENGINE, lost="instance-2")
        volumes = manifest.read(self.generation(start_seconds=60))["volumes"]
        self.assertIn(f"{BOARD}/{self.KEY}_board", volumes)
        self.assertIn(f"{NOTES}/{self.KEY}_notes", volumes)

    def test_an_engine_that_is_silent_is_not_waited_for_like_a_copy(self) -> None:
        self.change(self.ENGINE, pause=5)
        code, said = self.back_up(answer_seconds=2, copy_seconds=300)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {BOARD}/{self.KEY}_board: .* in 2 seconds")
        self.assertIn(f"saved {BOARD}/uploads", said)

    def test_a_dump_that_is_given_up_ends_in_the_engine(self) -> None:
        self.change(self.ENGINE, stuck_in=f"dump/central/{self.KEY}.sh")
        self.apps = {self.ENGINE: QUIET, BOARD: self.apps[BOARD]}
        shutil.rmtree(self.root / "engine" / "notes")
        code, said = self.back_up(copy_seconds=2)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {BOARD}/{self.KEY}_board: .* in 2 seconds")
        self.assert_ended(self.stuck_dump())

    def test_a_dump_that_ends_early_is_no_backup(self) -> None:
        for fault in ({"silent": True}, {"cut": 40}, {"mute": True}):
            with self.subTest(fault=fault):
                self.change(self.ENGINE, silent=False, cut=0, mute=False)
                self.change(self.ENGINE, **fault)
                code, said = self.back_up()
                self.assertEqual(code, 1)
                self.assertIn(f"FAILED {BOARD}/{self.KEY}_board: ", said)
                self.assertIn(f"FAILED {NOTES}/{self.KEY}_notes: ", said)
                time.sleep(1)

    def test_a_name_that_means_something_else_fails_and_stops_no_other(self) -> None:
        self.give_database("host=192.0.2.7", "somebody")
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {self.ENGINE}/{self.KEY}: .*host=192.0.2.7")
        self.assertIn(f"saved {BOARD}/{self.KEY}_board", said)
        self.assertNotIn("dump host=192.0.2.7", self.calls())

    def test_a_deployed_app_without_its_database_fails_the_first_backup(self) -> None:
        shutil.rmtree(self.root / "engine" / "notes")
        for run in ("first", "second"):
            with self.subTest(run=run):
                code, said = self.back_up()
                self.assertEqual(code, 1)
                self.assertIn(f"FAILED {NOTES}/{self.KEY}_notes: ", said)
                self.assertIn(f"saved {BOARD}/{self.KEY}_board", said)
                time.sleep(1)

    def test_an_app_before_its_first_deploy_needs_no_database_yet(self) -> None:
        shutil.rmtree(self.root / "engine" / "notes")
        self.change(NOTES, deployments=[])
        generation = self.generation()
        self.assertIn(
            f"{NOTES}/{self.KEY}_notes", manifest.read(generation)["left_out"]
        )

    def test_an_engine_that_is_not_there_fails_a_deployed_app_only(self) -> None:
        cluster = self.read_cluster()
        del cluster[self.ENGINE]
        self.write_cluster(cluster)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {BOARD}/{self.KEY}_board: ", said)
        shutil.rmtree(self.backups)
        self.backups.mkdir()
        for role in (BOARD, NOTES):
            self.change(role, deployments=[])
        document = manifest.read(self.generation())
        self.assertEqual({*document["volumes"]}, {f"{BOARD}/uploads"})
        self.assertIn(f"{BOARD}/{self.KEY}_board", document["left_out"])

    def test_what_a_test_or_a_restore_left_is_named_and_an_app_is_saved(self) -> None:
        for name in (
            f"{self.ENGINE}{SIGN_IN_SUFFIX}",
            f"{FRESH}_0123456789ab_01234567",
            f"{REPLACED}_0123456789ab_01234567",
        ):
            self.give_database(name, "somebody")
        self.give_database(f"{FRESH}_of_an_app", "somebody")
        document = manifest.read(self.generation())
        self.assertEqual(
            {what for what in document["volumes"] if what.startswith(self.ENGINE)},
            {f"{self.ENGINE}/{self.KEY}_{FRESH}_of_an_app"},
        )
        self.assertEqual(
            4,
            sum(
                what.startswith(f"{self.ENGINE}/{self.KEY}_")
                for what in document["left_out"]
            ),
        )

    def test_a_lost_database_fails_each_run_as_long_as_an_app_needs_it(self) -> None:
        self.give_database("left-behind", "somebody")
        self.generation()
        for name in ("notes", "left-behind"):
            shutil.rmtree(self.root / "engine" / name)
        time.sleep(1)
        needed, forgotten = (
            f"{NOTES}/{self.KEY}_notes",
            f"{self.ENGINE}/{self.KEY}_left-behind",
        )
        for first in (True, False):
            with self.subTest(first=first):
                code, said = self.back_up()
                self.assertEqual(code, 1)
                self.assertIn(f"FAILED {needed}: {LOST}", said)
                self.assertEqual(first, f"FAILED {forgotten}: {LOST}" in said)
                time.sleep(1)
        self.apps = {**self.apps, NOTES: QUIET}
        left_out = manifest.read(self.generation())["left_out"]
        self.assertEqual(LOST, left_out[forgotten])

    def test_a_new_instance_in_the_place_of_another_is_no_loss(self) -> None:
        self.generation()
        self.change(
            self.ENGINE,
            claims=["instance-2", "instance-3"],
            instances={"instance-2": "primary", "instance-3": "replica"},
        )
        self.assertNotIn(
            f"{self.ENGINE}/instance-1", manifest.read(self.generation())["left_out"]
        )

    def test_a_database_an_app_took_over_is_no_loss(self) -> None:
        apps = self.apps
        self.apps = {**apps, NOTES: QUIET}
        self.generation()
        self.apps = apps
        volumes = manifest.read(self.generation())["volumes"]
        self.assertIn(f"{NOTES}/{self.KEY}_notes", volumes)
        self.assertNotIn(f"{self.ENGINE}/{self.KEY}_notes", volumes)


class TestCentralBackupOfPostgreSQL(EngineCase, unittest.TestCase):
    def test_an_extension_no_restore_can_place_fails_its_database(self) -> None:
        shutil.rmtree(self.root / "engine" / "notes")
        self.give_database("notes", "notes", odd="its_own")
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {NOTES}/{self.KEY}_notes: .* odd .*its_own")
        self.assertIn(f"saved {BOARD}/{self.KEY}_board", said)

    def test_no_function_of_an_app_runs_as_the_administrator(self) -> None:
        own = self.root / "engine" / "board" / "own_function"
        own.touch()
        self.generation()
        self.assertEqual("", self.word(own))


class TestCentralBackupOfMariaDB(MariaDBCase, TestCentralBackup):
    def test_a_view_no_restore_can_place_fails_its_database(self) -> None:
        (self.root / "engine" / "notes" / "foreign").touch()
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {NOTES}/{self.KEY}_notes: 'seen' of notes")
        self.assertIn(f"saved {BOARD}/{self.KEY}_board", said)


if __name__ == "__main__":
    unittest.main()
