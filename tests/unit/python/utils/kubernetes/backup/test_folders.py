# covers: utils/kubernetes/backup/folders.py
from __future__ import annotations

import os
import unittest
import unittest.mock as mock
from types import SimpleNamespace

from utils.kubernetes.backup import folders
from utils.kubernetes.backup.errors import BackupError

from ._case import ScratchCase


class TestFolders(ScratchCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = self.scratch

    def test_the_way_to_a_folder_outlives_its_name(self) -> None:
        folder = self.root / "folder"
        folder.mkdir()
        way = folders.way_to(folders.open_own(folder))
        folder.rename(self.root / "renamed")
        (way / "file").touch()
        self.assertTrue((self.root / "renamed" / "file").is_file())

    def test_only_a_folder_made_here_is_given_away(self) -> None:
        above = folders.open_folder(self.root)
        owner = self.root.stat()
        for given in ([(owner.st_uid, owner.st_gid)], []):
            with (
                self.subTest(given=given),
                mock.patch.object(folders.os, "fchown") as fchown,
            ):
                folders.open_shared("folder", above, owner)
                calls = [call.args[1:] for call in fchown.call_args_list]
                self.assertEqual(calls, given)

    def test_a_message_names_the_place_of_a_folder(self) -> None:
        way = folders.way_to(folders.open_own(self.root))
        kept = f"/proc/self and {way}0000 stay"
        told = folders.named(f"no room in {way}/file, and {kept}")
        self.assertEqual(told, f"no room in {self.root}/file, and {kept}")

    def test_a_folder_of_another_account_is_refused(self) -> None:
        above, group = folders.open_folder(self.root), self.root.stat().st_gid
        (self.root / "folder").mkdir()
        with mock.patch.object(folders.os, "geteuid", return_value=-1):
            with self.assertRaisesRegex(BackupError, "another account"):
                folders.open_own(self.root)
            with self.assertRaisesRegex(BackupError, "another account"):
                folders.open_listed("folder", above, group)

    def test_a_filled_folder_of_something_else_is_no_repository(self) -> None:
        above, group = folders.open_folder(self.root), self.root.stat().st_gid
        (self.root / "folder").mkdir()
        with mock.patch.object(folders.os, "fchown") as fchown:
            folders.open_listed("folder", above, group + 1)
            fchown.assert_called_once()
            (self.root / "folder" / "file").touch()
            folders.open_listed("folder", above, group)
            for other, mode in ((group + 1, 0o750), (group, 0o2750), (group, 0o755)):
                (self.root / "folder").chmod(mode)
                with (
                    self.subTest(other=other, mode=mode),
                    self.assertRaisesRegex(BackupError, "not made for these"),
                ):
                    folders.open_listed("folder", above, other)

    def test_a_folder_that_others_may_fill_is_refused(self) -> None:
        for mode in (0o770, 0o702):
            self.root.chmod(mode)
            with (
                self.subTest(mode=mode),
                self.assertRaisesRegex(BackupError, "may fill it"),
            ):
                folders.open_own(self.root)
        self.root.chmod(0o755)
        folders.open_own(self.root)

    def test_a_way_that_others_may_change_is_refused(self) -> None:
        inner = self.root / "above" / "inner"
        inner.mkdir(parents=True)
        inner.chmod(0o755)
        for mode, is_safe in ((0o755, True), (0o1777, True), (0o777, False)):
            inner.parent.chmod(mode)
            with self.subTest(mode=mode):
                if is_safe:
                    os.close(folders.open_safe(inner))
                    continue
                with self.assertRaisesRegex(BackupError, "may change what lies in"):
                    folders.open_safe(inner)

    def test_a_way_through_a_folder_of_another_account_is_refused(self) -> None:
        inner = self.root / "above" / "inner"
        inner.mkdir(parents=True)
        inner.chmod(0o755)
        inner.parent.chmod(0o755)
        fstat, foreign = os.fstat, inner.parent.stat().st_ino

        def seen(handle: int) -> SimpleNamespace:
            state = fstat(handle)
            uid = -1 if state.st_ino == foreign else state.st_uid
            return SimpleNamespace(st_uid=uid, st_mode=state.st_mode)

        os.close(folders.open_safe(inner))
        with (
            mock.patch.object(folders.os, "fstat", seen),
            self.assertRaisesRegex(
                BackupError, f"may change what lies in {inner.parent}$"
            ),
        ):
            folders.open_safe(inner)

    def test_a_link_on_the_way_is_named_by_its_whole_path(self) -> None:
        (self.root / "real" / "inner").mkdir(parents=True)
        way = self.root / "way"
        way.symlink_to(self.root / "real")
        with self.assertRaisesRegex(BackupError, f"^{way} is no folder: .*link"):
            folders.open_safe(way / "inner")

    def test_what_is_no_folder_is_refused(self) -> None:
        (self.root / "file").touch()
        (self.root / "link").symlink_to(self.root)
        for name in ("file", "link", "gone"):
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(BackupError, "is no folder"),
            ):
                folders.open_own(self.root / name)


if __name__ == "__main__":
    unittest.main()
