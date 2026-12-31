# covers: roles/svc-bkp-kubernetes-2-local/files/** roles/sys-ctl-cln-bkps/files/python/script.py utils/kubernetes/** utils/recovery/** roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/_*.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/**

from __future__ import annotations

import os
import shutil
import signal
import stat
import subprocess
import time
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.kubernetes.backup.workloads import BACKUP_MARK
from utils.recovery import manifest

from ._case import (
    DATABASE,
    FILES,
    QUIET,
    SHOP,
    WIKI,
    BackupCase,
    deployment,
    fingerprint,
)


class TestBackup(BackupCase, unittest.TestCase):
    def test_an_app_stands_still_while_its_files_are_read(self) -> None:
        self.generation()
        for role, name, claim in ((FILES, "files", "data"), (SHOP, "shop", "uploads")):
            with self.subTest(role=role):
                order = [
                    self.calls().index(call)
                    for call in (
                        f"scale {role}/{name} 0",
                        f"mount {role}/{claim}",
                        f"scale {role}/{name} 1",
                    )
                ]
                self.assertEqual(order, sorted(order))
        self.assertFalse([call for call in self.calls() if DATABASE in call])

    def test_a_service_that_declares_it_runs_on(self) -> None:
        self.apps[FILES] = {**QUIET, "running": ["files"]}
        self.generation()
        self.assertNotIn(f"scale {FILES}/files 0", self.calls())

    def test_what_a_role_leaves_out_is_named(self) -> None:
        self.apps[FILES] = {**QUIET, "left_out": ["data"]}
        self.apps[SHOP] = {**self.apps[SHOP], "unsaved": ["shop"]}
        generation = self.generation()
        document = manifest.read(generation)
        self.assertEqual(
            sorted(document["left_out"]), [f"{FILES}/data", f"{SHOP}/uploads"]
        )
        self.assertFalse((generation / FILES).exists())

    def test_a_backup_that_saved_nothing_fails_and_leaves_nothing(self) -> None:
        empty = {**QUIET, "left_out": ["data"]}
        for apps in ({}, {FILES: empty}):
            with self.subTest(apps=apps):
                self.apps = apps
                code, said = self.back_up()
                self.assertEqual(code, 1)
                self.assertIn("nothing was saved", said)
                self.assertEqual(self.saved() + self.unfinished(), [])

    def test_empty_volumes_are_no_backup(self) -> None:
        self.apps = {FILES: QUIET}
        marker = self.volume(FILES, "data") / "deep" / "marker"
        marker.unlink()
        code, said = self.back_up()
        self.assertEqual(code, 1, said)
        self.assertEqual(self.saved(), [])

    def test_a_full_disk_fails_and_keeps_the_older_backup(self) -> None:
        older = self.generation()
        held = fingerprint(older)
        time.sleep(1)
        code, said = self.back_up(reserve_percent=100)
        self.assertEqual(code, 1)
        self.assertIn("stay free", said)
        self.assertEqual(self.saved(), [older])
        self.assertEqual(self.unfinished(), [])
        self.assertEqual(fingerprint(older), held)
        self.assert_everything_runs()

    def test_a_volume_without_room_leaves_the_others_theirs(self) -> None:
        self.change(FILES, kib=10**15)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {FILES}/data: .* stay free")
        (generation,) = self.saved()
        self.assertFalse((generation / FILES / "data").exists())
        self.assertTrue((generation / SHOP / "uploads/files/marker").exists())
        self.assert_everything_runs()

    def test_no_app_stops_for_a_backup_without_room(self) -> None:
        self.assertEqual(self.back_up(reserve_percent=100)[0], 1)
        self.assertFalse((self.root / "calls").exists())

    def test_a_backup_that_fails_leaves_no_empty_repository(self) -> None:
        self.assertEqual(self.back_up(reserve_percent=100)[0], 1)
        self.assertEqual(list(self.backups.glob("*/*")), [])

    def test_no_app_stops_for_an_account_that_ends_meanwhile(self) -> None:
        self.give_token(61)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {FILES}: the token of the deploy account ends", said)
        self.assertFalse((self.root / "calls").exists())
        self.give_token(3600)
        self.generation()

    def test_an_account_that_ends_between_two_volumes_saves_no_second_one(self) -> None:
        workloads = [deployment("files", "data", "more")]
        self.change(FILES, deployments=workloads, claims=["data", "more"], pause=10)
        self.apps = {FILES: QUIET}
        self.give_token(81)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"saved {FILES}/data", said)
        self.assertIn(
            f"FAILED {FILES}/more: the token of the deploy account ends", said
        )
        self.assert_everything_runs()

    def test_a_pod_that_ended_holds_no_volume(self) -> None:
        for phase in ("Failed", "Succeeded"):
            with self.subTest(phase=phase):
                labels = {"name": "files-old", "labels": {"app": "files"}}
                ended = {"metadata": labels, "spec": {}, "status": {"phase": phase}}
                self.change(FILES, pods=[ended])
                self.generation()

    def test_an_app_that_does_not_stop_in_time_runs_again(self) -> None:
        labels = {"name": "files-old", "labels": {"app": "files"}}
        stuck = {"metadata": labels, "spec": {}, "status": {"phase": "Running"}}
        self.change(FILES, pods=[stuck])
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn("files-old did not end", said)
        self.assert_everything_runs()

    def test_a_copy_without_an_end_fails(self) -> None:
        self.change(FILES, pause=60)
        code, said = self.back_up(copy_seconds=20)
        self.assertEqual(code, 1)
        self.assertIn("measure_files.sh did not end in 20 seconds", said)
        self.assertTrue((self.saved()[0] / SHOP / "uploads").is_dir())
        self.assert_everything_runs()

    def test_a_dump_that_is_given_up_ends_in_the_pod(self) -> None:
        for role, dump in ((SHOP, "dump/postgres.sh"), (WIKI, "dump/mariadb.sh")):
            with self.subTest(role=role):
                self.change(role, stuck_in=dump)
                code, said = self.back_up(copy_seconds=2)
                self.assertEqual(code, 1)
                self.assertRegex(said, f"FAILED {role}/{DATABASE}: .* in 2 seconds")
                self.assert_ended(self.stuck_dump())
                self.change(role, stuck_in="")

    def test_a_second_backup_leaves_the_first_alone(self) -> None:
        (self.volume(FILES, "data") / "same").write_text("same")
        first = self.generation()
        held = fingerprint(first)
        self.fill("second")
        second = self.generation()
        self.assertEqual(fingerprint(first), held)
        same, changed = (
            Path(FILES, "data/files", name) for name in ("same", "deep/marker")
        )
        self.assertTrue((first / same).samefile(second / same))
        self.assertFalse((first / changed).samefile(second / changed))
        self.assertEqual(self.word(second / changed), "second")

    def test_only_the_owner_enters_a_backup(self) -> None:
        self.volume(FILES, "data").chmod(0o777)
        generation = self.generation()
        repository = generation.parent
        for folder, rights in (
            (generation, 0o700),
            (repository, 0o750),
            (repository.parent, 0o700),
        ):
            with self.subTest(folder=folder):
                self.assertEqual(stat.S_IMODE(folder.stat().st_mode), rights)
        written = (generation / "manifest.json", *generation.glob("*/*/sql/*"))
        for path in written:
            with self.subTest(path=path):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode) & 0o077, 0)

    def test_an_answer_that_lost_its_end_is_no_backup(self) -> None:
        self.change(FILES, cut=512)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {FILES}/data: data did not arrive complete", said)
        (generation,) = self.saved()
        self.assertEqual(list(manifest.read(generation)["failed"]), [f"{FILES}/data"])
        self.assertFalse((generation / FILES / "data").exists())
        self.assertTrue((generation / SHOP / "uploads/files/marker").exists())
        self.assert_everything_runs()

    def test_a_volume_that_tells_no_size_is_no_backup(self) -> None:
        self.change(FILES, mute=True)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {FILES}/data: data did not tell its size", said)
        self.assert_everything_runs()

    def test_a_volume_no_server_can_mount_is_named(self) -> None:
        self.change(FILES, unmountable=["data"])
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn("no server fits", said)
        self.assert_everything_runs()

    def test_a_dump_that_ends_early_is_no_backup(self) -> None:
        for role in (SHOP, WIKI):
            self.change(role, silent=True)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        for role in (SHOP, WIKI):
            with self.subTest(role=role):
                self.assertIn(f"FAILED {role}/{DATABASE}", said)
                self.assertFalse((self.saved()[0] / role / DATABASE).exists())

    def test_a_namespace_that_was_saved_and_is_gone_fails(self) -> None:
        self.generation()
        cluster = self.read_cluster()
        del cluster[WIKI]
        self.write_cluster(cluster)
        time.sleep(1)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {WIKI}: the cluster lost its namespace", said)

    def test_a_volume_that_was_saved_and_is_gone_fails(self) -> None:
        for silent in (True, False):
            with self.subTest(silent=silent):
                self.change(SHOP, claims=[DATABASE, "uploads"], unmountable=[])
                self.generation()
                self.change(SHOP, unmountable=["uploads"], silent=silent)
                time.sleep(1)
                self.assertEqual(self.back_up()[0], 1)
                self.change(SHOP, claims=[DATABASE], silent=False)
                time.sleep(1)
                code, said = self.back_up()
                self.assertEqual(code, 1)
                lost = f"FAILED {SHOP}/uploads: the cluster lost this volume"
                self.assertIn(lost, said)
                self.generation()

    def test_a_lost_volume_stays_listed_as_long_as_a_backup_holds_it(self) -> None:
        older, what = self.generation(), f"{SHOP}/uploads"
        self.change(SHOP, claims=[DATABASE])
        time.sleep(1)
        self.assertEqual(self.back_up()[0], 1)
        for _ in range(2):
            document = manifest.read(self.generation())
            self.assertEqual(document["failed"], {})
            self.assertIn("the cluster lost this volume", document["left_out"][what])
        shutil.rmtree(older)
        self.assertNotIn(what, manifest.read(self.generation())["left_out"])

    def test_a_volume_that_comes_back_can_be_lost_again(self) -> None:
        self.generation()
        for _ in range(2):
            self.change(SHOP, claims=[DATABASE])
            time.sleep(1)
            self.assertEqual(self.back_up()[0], 1)
            self.generation()
            self.change(SHOP, claims=[DATABASE, "uploads"])
            document = manifest.read(self.generation())
            self.assertNotIn(f"{SHOP}/uploads", document["left_out"])
            self.assertIn(f"{SHOP}/uploads", document["volumes"])

    def test_a_volume_that_was_left_out_and_is_gone_is_no_loss(self) -> None:
        self.generation()
        app = self.apps[SHOP]
        self.apps[SHOP] = {**app, "left_out": [*app["left_out"], "uploads"]}
        self.generation()
        self.change(SHOP, claims=[DATABASE])
        self.assertNotIn(
            f"{SHOP}/uploads", manifest.read(self.generation())["left_out"]
        )

    def test_an_app_that_left_the_inventory_fails_one_run_only(self) -> None:
        older = self.generation()
        app = self.apps.pop(WIKI)
        time.sleep(1)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {WIKI}: it is no longer in the inventory", said)
        self.assertTrue((older / WIKI).is_dir())
        for _ in range(2):
            generation = self.generation()
            self.assertIn(WIKI, manifest.read(generation)["left_out"])
        self.apps[WIKI] = app
        self.assertTrue((self.generation() / WIKI).is_dir())
        del self.apps[WIKI]
        time.sleep(1)
        self.assertEqual(self.back_up()[0], 1)

    def test_an_app_whose_namespace_went_with_it_is_no_loss(self) -> None:
        for is_strict in (False, True):
            with self.subTest(is_strict=is_strict):
                cluster = self.read_cluster()
                apps = dict(self.apps)
                self.generation()
                del self.apps[WIKI]
                self.write_cluster({k: v for k, v in cluster.items() if k != WIKI})
                if is_strict:
                    (self.root / "strict").touch()
                document = manifest.read(self.generation())
                self.assertEqual(document["left_out"], {})
                self.write_cluster(cluster)
                self.apps = apps

    def test_an_app_that_went_with_its_rights_is_named_once(self) -> None:
        self.generation()
        del self.apps[WIKI]
        cluster = self.read_cluster()
        self.write_cluster({k: v for k, v in cluster.items() if k != WIKI})
        (self.root / "strict").touch()
        dropped = f"dropped {WIKI}: it is no longer in the inventory"
        for times in (1, 0):
            time.sleep(1)
            code, said = self.back_up()
            self.assertEqual(code, 0, said)
            self.assertEqual(said.count(dropped), times, said)

    def test_an_app_from_before_that_cannot_be_asked_for_is_named_again(self) -> None:
        self.generation()
        del self.apps[WIKI]
        unreachable = self.root / "unreachable" / WIKI
        unreachable.mkdir(parents=True)
        time.sleep(1)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {WIKI}: kubectl get: Unable to connect")
        unreachable.rmdir()
        time.sleep(1)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {WIKI}: it is no longer in the inventory", said)

    def test_a_disk_that_refuses_one_dump_keeps_the_others(self) -> None:
        self.database(SHOP).write_text(os.urandom(2**19).hex())
        limited = ["prlimit", f"--fsize={2**18}", *self.command()]
        code, said = self.run_program(limited)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {SHOP}/{DATABASE}: .*File too large")
        (generation,) = self.saved()
        self.assertFalse((generation / SHOP / DATABASE).exists())
        self.assertTrue((generation / SHOP / "uploads/files/marker").exists())
        self.assertTrue((generation / WIKI / DATABASE).is_dir())
        self.assert_everything_runs()

    def test_an_older_backup_that_cannot_be_read_stops_no_new_one(self) -> None:
        (self.generation() / "manifest.json").write_text("{")
        self.generation()

    def test_a_right_that_ended_with_its_namespace_is_explained(self) -> None:
        (self.root / "strict").touch()
        self.apps["web-app-new"] = QUIET
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(
            "FAILED web-app-new: the cluster lost its namespace web-app-new, or the "
            "account of the deploy has no right to it",
            said,
        )
        self.assertTrue((self.saved()[0] / FILES).is_dir())

    def test_a_namespace_that_never_was_is_only_named(self) -> None:
        self.apps["web-app-new"] = QUIET
        generation = self.generation()
        self.assertIn("web-app-new", manifest.read(generation)["left_out"])


class TestStart(BackupCase, unittest.TestCase):
    def test_an_app_that_starts_late_is_saved_all_the_same(self) -> None:
        self.change(FILES, late=["files"])
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn(f"LATE {FILES}: files is not ready again", said)
        self.assertRegex(said, f"is complete, but {FILES} did not run again in time")
        (generation,) = self.saved()
        document = manifest.read(generation)
        self.assertEqual(document["failed"], {})
        self.assertEqual(list(document["late"]), [FILES])
        self.change(FILES, late=[])
        self.fill("second")
        code, said = self.recover(generation)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.markers(), {"first"})
        self.assertEqual(manifest.read(self.generation())["late"], {})

    def test_an_app_that_is_late_before_its_copy_is_not_saved(self) -> None:
        stopped = deployment("files", "data")
        stopped["metadata"]["annotations"] = {BACKUP_MARK: "1"}
        stopped["spec"]["replicas"] = 0
        self.change(FILES, deployments=[stopped], late=["files"])
        self.assertEqual(self.back_up()[0], 1)
        document = manifest.read(self.saved()[0])
        self.assertEqual(list(document["failed"]), [FILES])
        self.assertEqual(document["late"], {})

    def test_a_call_without_an_answer_leaves_no_app_stopped(self) -> None:
        self.change(FILES, refused=2, refusal="Unable to connect to the server")
        code, said = self.back_up(start_seconds=20)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.read_cluster()[FILES]["refused"], 0)
        self.assert_everything_runs()

    def test_a_cluster_that_answers_no_more_is_named(self) -> None:
        self.change(FILES, refused=1000, refusal="Unable to connect to the server")
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertRegex(said, f"LATE {FILES}: .* stays? stopped: kubectl")
        self.assertTrue((self.saved()[0] / FILES / "data/files/deep/marker").exists())

    def test_a_start_the_account_has_no_right_to_is_tried_once(self) -> None:
        refusal = "Error from server (Forbidden): no right"
        self.change(FILES, refused=1000, refusal=refusal)
        code, said = self.back_up(start_seconds=20)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"LATE {FILES}: files stays stopped: .*{refusal[-8:]}")
        self.assertEqual(self.read_cluster()[FILES]["refused"], 999)


class TestKilled(BackupCase, unittest.TestCase):
    def started(self) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            self.command(),
            env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def kill_while_reading(self) -> None:
        self.change(FILES, pause=30)
        run = self.started()
        self.await_call(f"mount {FILES}/data", 0)
        os.killpg(run.pid, signal.SIGKILL)
        run.wait()
        self.change(FILES, pause=0)

    def test_a_killed_run_is_cleaned_up(self) -> None:
        self.kill_while_reading()
        (files,) = self.read_cluster()[FILES]["deployments"]
        self.assertEqual(files["metadata"]["annotations"], {BACKUP_MARK: "1"})
        self.assertTrue(self.unfinished())
        code, said = self.back_up("--resume")
        self.assertEqual(code, 0, said)
        self.assertIn(f"{FILES}/files", said)
        self.assertEqual(self.saved() + self.unfinished(), [])
        self.assertEqual(self.read_cluster()[FILES]["pods"], [])
        self.assert_everything_runs()

    def test_a_dump_ends_in_the_pod_when_the_backup_is_killed(self) -> None:
        self.change(SHOP, stuck_in="dump/postgres.sh")
        run = self.started()
        dump = self.stuck_dump()
        run.kill()
        run.wait()
        self.assert_ended(dump)

    def test_the_next_backup_starts_what_a_killed_one_stopped(self) -> None:
        self.kill_while_reading()
        generation = self.generation()
        self.assertTrue((generation / FILES / "data/files/deep/marker").exists())
        self.assert_everything_runs()


if __name__ == "__main__":
    unittest.main()
