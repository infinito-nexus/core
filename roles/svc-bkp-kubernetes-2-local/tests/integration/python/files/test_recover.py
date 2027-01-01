# covers: roles/svc-bkp-kubernetes-2-local/files/** roles/sys-ctl-cln-bkps/files/python/script.py utils/kubernetes/** utils/recovery/** roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/_*.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/**

from __future__ import annotations

import gzip
import os
import shutil
import stat
import subprocess
import time
import unittest
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT
from utils.kubernetes.backup.workloads import RESTORE_MARK
from utils.recovery import manifest

from ._case import DATABASE, FILES, HOST, SHOP, WIKI, BackupCase, deployment

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


class TestRestore(BackupCase, unittest.TestCase):
    def test_volumes_and_databases_come_back(self) -> None:
        generation = self.generation()
        self.fill("second")
        (self.volume(FILES, "data") / "stray").touch()
        code, said = self.recover(generation)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.markers(), {"first"})
        self.assertFalse((self.volume(FILES, "data") / "stray").exists())
        self.assert_everything_runs()

    def test_one_app_comes_back_alone(self) -> None:
        generation = self.generation()
        self.fill("second")
        self.assertEqual(self.recover(generation, SHOP)[0], 0)
        self.assertEqual(self.markers(), {"first", "second"})
        self.assertEqual(self.word(self.database(WIKI)), "second")

    def test_files_keep_their_rights_and_time(self) -> None:
        data = self.volume(FILES, "data")
        (data / "closed" / "inner").mkdir(parents=True)
        (data / "closed" / "inner" / "-n\nodd name").touch()
        (data / "link").symlink_to("deep/marker")
        rights = {
            "deep/marker": 0o660,
            "closed/inner/-n\nodd name": 0o4755,
            "deep": 0o2770,
            "closed/inner": 0o500,
            "closed": 0o000 if os.geteuid() == 0 else 0o500,
        }
        for name, mode in rights.items():
            (data / name).chmod(mode)
            os.utime(data / name, (1_700_000_000, 1_700_000_000))
        generation = self.generation()
        self.fill("second")
        code, said = self.recover(generation)
        self.assertEqual(code, 0, said)
        for name, mode in rights.items():
            with self.subTest(name=name):
                state = (data / name).stat()
                self.assertEqual(stat.S_IMODE(state.st_mode), mode)
                self.assertEqual(state.st_mtime, 1_700_000_000)
        self.assertEqual(str((data / "link").readlink()), "deep/marker")

    def test_a_restore_that_broke_off_holds_the_app(self) -> None:
        generation = self.generation()
        self.fill("second")
        self.change(SHOP, unmountable=["uploads"])
        code, said = self.recover(generation)
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {SHOP}", said)
        shop = self.read_cluster()[SHOP]["deployments"][0]
        self.assertEqual(shop["spec"]["replicas"], 0)
        self.assertEqual(shop["metadata"]["annotations"], {RESTORE_MARK: "1"})

        code, said = self.back_up("--resume")
        self.assertEqual(code, 0, said)
        time.sleep(1)
        code, said = self.back_up()
        self.assertEqual(code, 1)
        self.assertIn("a restore that did not finish holds shop", said)
        self.assertFalse((self.saved()[-1] / SHOP).exists())

        self.change(SHOP, unmountable=[])
        code, said = self.recover_after_a_backup(generation)
        self.assertEqual(code, 1)
        self.assertIn("go on with --no-safety-backup", said)
        self.assertNotIn("Traceback", said)
        code, said = self.recover(generation)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.markers(), {"first"})
        self.assert_everything_runs()

    def test_the_state_of_now_is_saved_before_a_restore(self) -> None:
        generation = self.generation()
        self.fill("second")
        time.sleep(1)
        code, said = self.recover_after_a_backup(generation)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.markers(), {"first"})
        fresh = self.saved()[-1]
        self.assertNotEqual(fresh, generation)
        self.assertEqual(self.word(fresh / SHOP / "uploads/files/marker"), "second")

    def test_a_restore_without_its_caller_changes_nothing_later(self) -> None:
        generation = self.generation()
        for role, program in (
            (SHOP, "replay/postgres.sh"),
            (WIKI, "replay/mariadb.sh"),
            (WIKI, "swap/mariadb.sh"),
        ):
            with self.subTest(program=program):
                self.fill("second")
                seen = len(self.calls())
                self.change(role, dies_in=program)
                code, said = self.recover(generation, role)
                self.assertEqual(code, 1, said)
                self.await_call("ended alone", seen)
                self.assertEqual(self.word(self.database(role)), "second")
                self.change(role, dies_in="")
                code, said = self.recover(generation, role)
                self.assertEqual(code, 0, said)
                self.assertEqual(self.word(self.database(role)), "first")
                self.assertEqual({SHOP, WIKI}, self.left(self.database(role).parent))
                self.assertEqual(set(), self.left(self.volume(role, DATABASE)))
                self.assert_everything_runs()

    def test_a_restore_whose_answer_gets_lost_tells_the_truth(self) -> None:
        generation = self.generation()
        for role, program in (
            (SHOP, "replay/postgres.sh"),
            (WIKI, "replay/mariadb.sh"),
            (FILES, "receive_files.sh"),
            (FILES, "set_rights.sh"),
        ):
            with self.subTest(program=program):
                self.fill("second")
                self.change(role, unanswered=program)
                code, said = self.recover(generation)
                self.assertEqual(code, 0, said)
                self.assertEqual(self.markers(), {"first"})
                self.change(role, unanswered="")
                self.assert_everything_runs()

    @staticmethod
    def left(folder: Path) -> set[str]:
        return {path.name for path in folder.iterdir()}

    def test_a_database_somebody_dropped_comes_back(self) -> None:
        generation = self.generation()
        self.database(SHOP).unlink()
        code, said = self.recover(generation, SHOP)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.word(self.database(SHOP)), "first")

    def test_a_backup_with_a_gap_restores_nothing_unasked(self) -> None:
        self.change(SHOP, unmountable=["uploads"])
        self.assertEqual(self.back_up()[0], 1)
        self.change(SHOP, unmountable=[])
        (generation,) = self.saved()
        lost = f"{SHOP}/uploads"
        self.assertIn(lost, manifest.read(generation)["failed"])
        self.fill("second")
        for roles in ((), (FILES, SHOP)):
            with self.subTest(roles=roles):
                code, said = self.recover(generation, *roles)
                self.assertEqual(code, 1)
                self.assertIn(lost, said)
                self.assertEqual(self.markers(), {"second"})
        code, said = self.recover_after_a_backup(generation)
        self.assertEqual(code, 1)
        self.assertIn(lost, said)
        self.assertEqual(self.saved(), [generation])
        self.assertEqual(self.recover(generation, WIKI)[0], 0)
        self.assertEqual(self.word(self.database(WIKI)), "first")
        code, said = self.recover(generation, "--incomplete")
        self.assertEqual(code, 0, said)
        self.assertIn(f"it stays as it is: {lost}", said)
        self.assertEqual(self.word(self.database(SHOP)), "first")
        self.assertEqual(self.word(self.volume(SHOP, "uploads") / "marker"), "second")
        self.assertEqual(self.word(self.volume(FILES, "data") / "deep/marker"), "first")

    def test_a_backup_that_lost_a_part_replaces_nothing(self) -> None:
        generation = self.generation()
        self.fill("second")
        (generation / FILES / "data/files/deep/marker").unlink()
        dump = next((generation / SHOP / DATABASE / "sql").iterdir())
        os.truncate(dump, dump.stat().st_size - 4)
        dump = next((generation / WIKI / DATABASE / "sql").iterdir())
        with gzip.open(dump, "wb") as text:
            text.write(b"-- Dump completed\n")
        code, said = self.recover(generation)
        self.assertEqual(code, 1)
        for role in (FILES, SHOP, WIKI):
            with self.subTest(role=role):
                self.assertIn(f"FAILED {role}: ", said)
        self.assertEqual(self.markers(), {"second"})
        self.assert_everything_runs()

    def test_a_dump_with_a_damaged_block_stops_its_own_app_only(self) -> None:
        generation = self.generation()
        self.fill("second")
        dump = next((generation / SHOP / DATABASE / "sql").iterdir())
        dump.write_bytes(gzip.compress(b"")[:10] + b"\xff" * 32)
        code, said = self.recover(generation)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {SHOP}: .* is damaged")
        self.assertNotIn("Traceback", said)
        self.assertEqual(self.word(self.database(SHOP)), "second")
        self.assertEqual(self.word(self.database(WIKI)), "first")
        self.assert_everything_runs()

    def test_a_volume_that_does_not_confirm_its_files_is_not_restored(self) -> None:
        generation = self.generation()
        self.change(FILES, mute=True)
        code, said = self.recover(generation, FILES)
        self.assertEqual(code, 1)
        self.assertIn(f"FAILED {FILES}: data did not arrive complete", said)
        (files,) = self.read_cluster()[FILES]["deployments"]
        self.assertEqual(files["spec"]["replicas"], 0)

    def test_a_dump_without_an_end_is_not_replayed(self) -> None:
        generation = self.generation()
        dump = next((generation / WIKI / DATABASE / "sql").iterdir())
        with gzip.open(dump, "wb") as text:
            text.write(b"half\n")
        code, said = self.recover(generation, WIKI)
        self.assertEqual(code, 1)
        self.assertIn("has no end", said)
        self.assertEqual(self.word(self.database(WIKI)), "first")

    def test_a_volume_no_service_needs_any_more_can_stay_in_the_backup(self) -> None:
        self.change(SHOP, claims=["old", "uploads", DATABASE])
        (self.volume(SHOP, "old") / "marker").write_text("old\n")
        generation = self.generation()
        self.change(SHOP, claims=["uploads", DATABASE])
        self.fill("second")
        code, said = self.recover(generation, SHOP)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {SHOP}: .* no volume old, .* --incomplete")
        self.assertEqual(self.markers(), {"second"})
        self.assert_everything_runs()
        code, said = self.recover(generation, SHOP, "--incomplete")
        self.assertEqual(code, 0, said)
        self.assertIn(f"so it stays in the backup: {SHOP}/old", said)
        self.assertEqual(self.word(self.database(SHOP)), "first")
        self.assertEqual(self.word(self.volume(SHOP, "uploads") / "marker"), "first")
        self.assert_everything_runs()

    def test_a_volume_lost_before_the_backup_never_comes_back_empty(self) -> None:
        older = self.generation()
        self.change(SHOP, claims=[DATABASE])
        time.sleep(1)
        self.assertEqual(self.back_up()[0], 1)
        generation, what = self.generation(), f"{SHOP}/uploads"
        code, said = self.recover(generation, SHOP)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"does not hold {what}; .* --incomplete")
        self.database(SHOP).write_text("second\n")
        code, said = self.recover(generation, SHOP, "--incomplete")
        self.assertEqual(code, 1)
        self.assertIn(f"{SHOP} has no volume uploads; deploy it", said)
        self.assertEqual(self.word(self.database(SHOP)), "second")
        self.change(SHOP, claims=[DATABASE, "uploads"])
        self.fill("second")
        code, said = self.recover(generation, SHOP)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"does not hold {what}; .* --incomplete")
        self.assertEqual(self.markers(), {"second"})
        self.assert_everything_runs()
        code, said = self.recover(generation, SHOP, "--incomplete")
        self.assertEqual(code, 0, said)
        self.assertEqual(said.count(f"it stays as it is: {what}"), 1)
        self.assertEqual(self.word(self.database(SHOP)), "first")
        self.assertEqual(self.word(self.volume(SHOP, "uploads") / "marker"), "second")
        code, said = self.recover(older, SHOP)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.word(self.volume(SHOP, "uploads") / "marker"), "first")
        self.assert_everything_runs()

    def test_an_app_that_lost_all_its_volumes_is_never_skipped_in_silence(
        self,
    ) -> None:
        self.generation()
        self.change(FILES, claims=[])
        time.sleep(1)
        self.assertEqual(self.back_up()[0], 1)
        generation, what = self.generation(), f"{FILES}/data"
        self.change(FILES, claims=["data"])
        self.fill("second")
        code, said = self.recover(generation)
        self.assertEqual(code, 1)
        self.assertIn(f"does not hold {what}", said)
        self.assertEqual(self.markers(), {"second"})
        self.assert_everything_runs()
        code, said = self.recover(generation, "--incomplete")
        self.assertEqual(code, 0, said)
        self.assertIn(f"it stays as it is: {what}", said)
        self.assertEqual(self.word(self.database(SHOP)), "first")

    def test_a_volume_that_a_release_dropped_hinders_no_restore(self) -> None:
        self.generation()
        self.change(FILES, deployments=[deployment("files", "new")], claims=["new"])
        time.sleep(1)
        self.assertEqual(self.back_up()[0], 1)
        generation = self.generation()
        self.assertIn(f"{FILES}/data", manifest.read(generation)["left_out"])
        code, said = self.recover(generation)
        self.assertEqual(code, 0, said)
        self.assert_everything_runs()

    def test_a_volume_a_service_needs_is_never_left_out(self) -> None:
        generation = self.generation()
        self.fill("second")
        for absent, kept in (("uploads", DATABASE), (DATABASE, "uploads")):
            with self.subTest(absent=absent):
                self.change(SHOP, claims=[kept])
                code, said = self.recover(generation, SHOP, "--incomplete")
                self.assertEqual(code, 1)
                self.assertIn(f"{SHOP} has no volume {absent}; deploy it", said)
                self.assertEqual(self.markers(), {"second"})
                self.assert_everything_runs()

    def test_a_volume_the_backup_never_knew_stops_nothing_half_way(self) -> None:
        generation = self.generation()
        self.fill("second")
        self.change(FILES, deployments=[deployment("files", "data", "younger")])
        code, said = self.recover(generation, FILES, "--incomplete")
        self.assertEqual(code, 1)
        self.assertIn(f"{FILES} has no volume younger; deploy it", said)
        self.assertEqual(self.markers(), {"second"})
        self.assert_everything_runs()

    def test_a_restore_that_has_no_volume_to_fill_is_none(self) -> None:
        generation = self.generation()
        self.change(FILES, deployments=[deployment("files", "new")], claims=["new"])
        code, said = self.recover(generation, FILES, "--incomplete")
        self.assertEqual(code, 1)
        self.assertIn(f"{FILES} has none of the saved volumes any more", said)
        self.assert_everything_runs()

    def test_a_volume_that_is_younger_than_the_backup_is_named(self) -> None:
        generation = self.generation()
        self.change(FILES, claims=["data", "new"])
        code, said = self.recover(generation)
        self.assertEqual(code, 0, said)
        self.assertEqual(said.count("it stays as it is"), 1)
        self.assertIn(f"it stays as it is: {FILES}/new", said)

    @unittest.skipUnless(shutil.which("lsof"), "the clean-up asks lsof")
    def test_the_clean_up_leaves_the_backup_that_is_restored(self) -> None:
        for moment in ("before anything is replaced", "while files come back"):
            with self.subTest(moment=moment):
                self.fill("first")
                older, chosen, newest = (self.generation() for _ in range(3))
                self.fill("second")
                if moment == "while files come back":
                    self.change(FILES, pause=8)
                    said = self.during_a_restore_of(chosen, lambda _: self.clean_up())
                else:
                    code, said = self.recover_beside(self.cleaning(), chosen)
                    self.assertEqual(code, 0, said)
                self.assertFalse(older.exists())
                self.assertTrue(chosen.exists(), said)
                self.assertEqual(self.markers(), {"first"})
                self.assert_everything_runs()
                self.clean_up()
                self.assertEqual(self.saved(), [newest])

    def test_the_backup_that_is_restored_is_held_open(self) -> None:
        generation = self.generation()
        code, before = self.recover_beside([str(HOST / "open_files")], generation)
        self.assertEqual(code, 0, before)
        self.change(FILES, pause=1)
        meanwhile = []
        self.during_a_restore_of(
            generation,
            lambda restore: meanwhile.append(
                self.run_program(["ls", "-l", f"/proc/{restore}/fd"])[1]
            ),
        )
        for listed in (before, *meanwhile):
            self.assertIn(f"-> {generation}\n", listed)

    def during_a_restore_of(
        self, generation: Path, act: Callable[[int], object]
    ) -> str:
        """
        Args:
            generation: the backup to bring back.
            act: runs while files come back, and gets the process id.

        Returns:
            What the restore said.
        """
        seen = len(self.calls())
        with subprocess.Popen(
            self.recovery(generation, "--no-safety-backup"),
            env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as restore:
            self.await_call(f"mount {FILES}/data", seen)
            act(restore.pid)
            said, _ = restore.communicate()
        self.assertEqual(restore.returncode, 0, said)
        return said

    def test_a_copy_comes_back_only_from_a_safe_place(self) -> None:
        place = self.root / "restore"
        place.mkdir(0o700)
        generation = self.generation().rename(place / "20261229000000")
        self.fill("second")
        place.chmod(0o777)
        code, said = self.recover(generation)
        self.assertEqual(code, 1)
        self.assertIn("another account may change what lies in", said)
        self.assertEqual(self.markers(), {"second"})
        place.chmod(0o700)
        code, said = self.recover(generation)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.markers(), {"first"})

    def test_a_restore_names_what_it_cannot_do(self) -> None:
        generation = self.generation()
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        for given, roles, reason in (
            (elsewhere, (), "is no finished backup"),
            (generation, ("web-app-new",), "holds nothing of web-app-new"),
        ):
            with self.subTest(reason=reason):
                code, said = self.recover(given, *roles)
                self.assertEqual(code, 1)
                self.assertIn(reason, said)
        del self.apps[WIKI]
        code, said = self.recover(generation)
        self.assertEqual(code, 1)
        self.assertIn(f"the inventory has no {WIKI}", said)
        self.assert_everything_runs()


if __name__ == "__main__":
    unittest.main()
