# covers: utils/kubernetes/backup/folders.py utils/kubernetes/backup/generation.py
from __future__ import annotations

import json
import os
import stat
import unittest
import unittest.mock as mock
from types import SimpleNamespace
from typing import TYPE_CHECKING

from utils.kubernetes.backup import generation
from utils.kubernetes.backup.errors import BackupError, BusyError
from utils.recovery.layout import MANIFEST_SCHEMA

from ._case import ScratchCase

if TYPE_CHECKING:
    from pathlib import Path

GIB = 1024**3


def disk(free: int, inodes: int) -> SimpleNamespace:
    """
    Args:
        free: how many of 100 blocks of a GiB are free.
        inodes: how many of 100 inodes are free.
    """
    return SimpleNamespace(
        f_blocks=100, f_bavail=free, f_frsize=GIB, f_files=100, f_favail=inodes
    )


class GenerationCase(ScratchCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = self.scratch / "backups"
        self.root.mkdir()
        self.root.chmod(0o755)
        self.machine = self.scratch / "machine-id"
        self.machine.write_text("one\n")
        self.repository = self.open()

    def open(self) -> generation.Repository:
        return generation.Repository(self.root, "cluster", 15, self.machine)


class TestRoom(GenerationCase):
    def test_the_reserve_stays_free(self) -> None:
        for free, inodes, wanted, fits in (
            (20, 100, 4 * GIB, True),
            (20, 100, 5 * GIB, False),
            (15, 100, 0, False),
            (10, 100, 0, False),
            (90, 14, 0, False),
        ):
            with (
                self.subTest(free=free, inodes=inodes, wanted=wanted),
                mock.patch.object(
                    generation.os, "statvfs", return_value=disk(free, inodes)
                ),
            ):
                if fits:
                    self.repository.check_room(wanted)
                    continue
                with self.assertRaisesRegex(BackupError, "stay free"):
                    self.repository.check_room(wanted)


class TestOpenGeneration(GenerationCase):
    def setUp(self) -> None:
        super().setUp()
        self.settings = SimpleNamespace(
            backups=str(self.root), repository="cluster", reserve_percent=15
        )
        machine = mock.patch.object(generation, "MACHINE_ID", self.machine)
        machine.start()
        self.addCleanup(machine.stop)

    def content(self, path: Path) -> list[str]:
        """
        Args:
            path: a generation as the administrator names it.

        Returns:
            What lies in the folder that is opened for it.
        """
        handle = generation.open_generation(self.settings, path)
        self.addCleanup(os.close, handle)
        return os.listdir(handle)

    def generation(self, above: Path, content: str) -> Path:
        path = above / "20261229000000"
        path.mkdir(0o700)
        (path / content).touch()
        return path

    def test_one_of_the_repository_is_opened(self) -> None:
        path = self.generation(self.repository.path, "ours")
        link = self.root.parent / "link"
        link.symlink_to(self.root)
        self.settings.backups = str(link)
        for given in (path, link / path.relative_to(self.root)):
            with self.subTest(given=given):
                self.assertEqual(self.content(given), ["ours"])

    def test_a_link_leads_nowhere(self) -> None:
        elsewhere = self.root.parent / "restore"
        elsewhere.mkdir(0o700)
        self.generation(elsewhere, "older")
        for above in (self.repository.path, self.root.parent):
            link = above / "20261230000000"
            link.symlink_to(elsewhere / "20261229000000")
            with (
                self.subTest(above=above),
                self.assertRaisesRegex(BackupError, "is no folder"),
            ):
                self.content(link)
        way = self.root.parent / "way"
        way.symlink_to(elsewhere)
        with self.assertRaisesRegex(BackupError, "is no folder"):
            self.content(way / "20261229000000")

    def test_a_folder_put_in_the_place_of_the_repository_is_refused(self) -> None:
        place = self.repository.path
        path = self.generation(place, "ours")
        place.rename(place.with_name("aside"))
        place.mkdir(0o700)
        self.generation(place, "forged")
        with self.assertRaisesRegex(BackupError, "not made for these backups"):
            self.content(path)

    def test_one_from_another_place_needs_a_safe_way(self) -> None:
        elsewhere = self.root.parent / "restore"
        elsewhere.mkdir(0o700)
        path = self.generation(elsewhere, "copied")
        self.assertEqual(self.content(path), ["copied"])
        elsewhere.chmod(0o777)
        with self.assertRaisesRegex(BackupError, "may change what lies in"):
            self.content(path)

    def test_a_refused_copy_is_named_by_its_whole_path(self) -> None:
        elsewhere = self.root.parent / "restore"
        elsewhere.mkdir(0o700)
        path = self.generation(elsewhere, "copied")
        path.chmod(0o770)
        with self.assertRaisesRegex(BackupError, f"^{path} belongs to another"):
            self.content(path)

    def test_one_of_the_repository_is_opened_from_beside_another(self) -> None:
        path = self.generation(self.repository.path, "ours")
        beside = path.with_name("20261230000000")
        beside.mkdir(0o700)
        self.root.chmod(0o777)
        back = path.relative_to(beside, walk_up=True)
        for given in (
            beside / back,
            path / beside.relative_to(path, walk_up=True) / back,
        ):
            with self.subTest(given=given):
                self.assertEqual(self.content(given), ["ours"])

    def test_a_way_back_that_leads_elsewhere_is_refused(self) -> None:
        path = self.generation(self.repository.path, "ours")
        elsewhere = self.root.parent / "restore"
        inner = elsewhere / "inner"
        inner.mkdir(0o700, parents=True)
        forged = self.generation(elsewhere, "forged")
        elsewhere.chmod(0o777)
        link = self.repository.path / "link"
        link.symlink_to(inner)
        for given, reason in (
            (path / forged.relative_to(path, walk_up=True), "may change what lies in"),
            (link / path.relative_to(link, walk_up=True), "is no folder"),
        ):
            with (
                self.subTest(given=given),
                self.assertRaisesRegex(BackupError, reason),
            ):
                self.content(given)


class TestRepository(GenerationCase):
    def test_nobody_else_changes_it(self) -> None:
        path = self.repository.path
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o750)
        path.chmod(0o700)
        self.open()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o750)

    def test_a_finished_one_that_was_hidden_comes_back(self) -> None:
        hidden = self.repository.path / ".20260101000000"
        hidden.mkdir()
        (hidden / "manifest.json").write_text(json.dumps({"schema": MANIFEST_SCHEMA}))
        with self.repository.locked():
            names = [path.name for path in self.repository.generations()]
        self.assertEqual(names, ["20260101000000"])

    def test_a_claim_is_saved_once(self) -> None:
        fresh = generation.Generation(self.repository, "20260101000000")
        with fresh.part("role", "claim", "files") as target:
            (target / "file").touch()
        with (
            self.assertRaisesRegex(BackupError, "saved already"),
            fresh.part("role", "claim", "files"),
        ):
            self.fail("two copies in one folder")
        self.assertTrue((target / "file").is_file())

    def test_the_older_files_are_found_whoever_renames_them(self) -> None:
        older = self.repository.path / "20260101000000"
        files = older / "role" / "claim" / "files"
        files.mkdir(parents=True)
        (files / "file").touch()
        before = self.repository.files_before("role", "claim")
        older.rename(older.with_name("aside"))
        self.assertTrue((before / "file").is_file())

    def outside(self) -> Path:
        """
        Returns:
            A folder that is none of the backups, with one folder in it.
        """
        outside = self.root.parent / "outside"
        (outside / ".kept").mkdir(parents=True)
        outside.chmod(0o755)
        return outside

    def swap(self, path: Path, target: Path) -> None:
        """
        Args:
            path: a folder of the backups that the account ``backup`` may rename.
            target: where a link leads that takes its place.
        """
        path.rename(path.with_name("aside"))
        path.symlink_to(target)

    def test_a_link_in_the_place_of_a_folder_is_not_followed(self) -> None:
        outside = self.outside()
        for path in (self.repository.path, self.repository.path.parent):
            with self.subTest(path=path.name):
                self.swap(path, outside)
                with self.assertRaisesRegex(BackupError, "is no folder"):
                    self.open()
                self.assertEqual(stat.S_IMODE(outside.stat().st_mode), 0o755)
                self.assertEqual([*outside.iterdir()], [outside / ".kept"])
                path.unlink()
                path.with_name("aside").rename(path)

    def test_a_link_that_comes_later_changes_nothing_outside(self) -> None:
        outside, path = self.outside(), self.repository.path
        (path / "20260101000000").mkdir()
        self.swap(path, outside)
        with self.repository.locked():
            fresh = generation.Generation(self.repository, "20260102000000")
            unfinished = path.with_name("aside") / ".20260102000000"
            self.swap(unfinished, outside)
            with fresh.part("role", "claim", "files") as target:
                (target / "file").touch()
            saved = unfinished.with_name("aside") / "role" / "claim" / "files"
            self.assertTrue((saved / "file").is_file())
            unfinished.unlink()
        self.assertEqual([*outside.iterdir()], [outside / ".kept"])

    def test_only_what_this_account_made_is_an_older_generation(self) -> None:
        for name in ("20260101000000", "20260102000000"):
            (self.repository.path / name).mkdir()
        self.swap(self.repository.path / "20260102000000", self.outside())
        (self.repository.path / "aside").rmdir()
        names = [path.name for path in self.repository.generations()]
        self.assertEqual(names, ["20260101000000"])
        with mock.patch.object(generation.os, "geteuid", return_value=-1):
            self.assertEqual(self.repository.generations(), [])

    def test_the_folder_above_all_backups_has_to_be_there(self) -> None:
        with self.assertRaisesRegex(BackupError, "is missing"):
            generation.Repository(self.root / "gone", "cluster", 15, self.machine)

    def test_a_second_run_is_kept_out(self) -> None:
        with (
            self.repository.locked(),
            self.assertRaises(BusyError),
            self.open().locked(),
        ):
            self.fail("two runs at once")

    def test_leftovers_go_and_finished_ones_stay(self) -> None:
        for name in ("20260101000000", ".20260102000000"):
            (self.repository.folder / name / "app").mkdir(parents=True)
        with self.repository.locked():
            names = [path.name for path in self.repository.folder.iterdir()]
        self.assertEqual(names, ["20260101000000"])

    def test_a_repository_without_a_generation_goes(self) -> None:
        with self.repository.locked():
            pass
        self.assertFalse(self.repository.path.exists())

    def test_who_is_kept_out_removes_nothing(self) -> None:
        with self.repository.locked():
            with self.assertRaises(BusyError), self.open().locked():
                self.fail("two runs at once")
            self.assertTrue(self.repository.path.is_dir())


class TestSettle(GenerationCase):
    def test_only_the_same_file_is_shared(self) -> None:
        before, fresh = self.root / "before", self.root / "fresh"
        for folder in (before, fresh):
            folder.mkdir()
            for name in ("same", "content", "rights", "time", "kind"):
                (folder / name).write_text(name)
                os.utime(folder / name, (1000, 1000))
        (fresh / "content").write_text("CONTENT")
        os.utime(fresh / "content", (1000, 1000))
        (fresh / "rights").chmod(0o600)
        os.utime(fresh / "time", (2000, 2000))
        (before / "kind").unlink()
        (before / "kind").mkdir()
        (fresh / "new").touch()
        count = generation.settle(fresh, before)
        shared = [p.name for p in fresh.iterdir() if p.stat().st_nlink > 1]
        self.assertEqual(shared, ["same"])
        self.assertEqual((count["files"], count["linked"]), (6, 1))
        with (before / "content").open() as older:
            self.assertEqual(older.read(), "content")

    def test_a_link_counts_whatever_it_leads_to(self) -> None:
        fresh = self.root / "fresh"
        (fresh / "folder").mkdir(parents=True)
        before = generation.settle(fresh, None)
        for name, target in (("inside", "folder"), ("nowhere", "gone")):
            (fresh / name).symlink_to(target)
        self.assertEqual(before["files"], 0)
        self.assertEqual(generation.settle(fresh, None)["files"], 2)

    def test_a_link_in_an_older_backup_leads_nowhere(self) -> None:
        outside, before, fresh = (self.root / n for n in ("outside", "before", "fresh"))
        for folder in (outside, before, fresh / "folder"):
            folder.mkdir(parents=True)
        for path in (outside / "file", fresh / "folder" / "file"):
            path.write_text("same")
            os.utime(path, (1000, 1000))
        (before / "folder").symlink_to(outside)
        generation.settle(fresh, before)
        self.assertFalse((outside / "file").samefile(fresh / "folder" / "file"))


if __name__ == "__main__":
    unittest.main()
