# covers: cli/administration/roles/checkout/exclude.py tests/unit/python/cli/administration/roles/_fixtures.py utils/roles/custom.py
from __future__ import annotations

import fcntl
import tempfile
import threading
import unittest
from pathlib import Path

from cli.administration.roles.checkout.exclude import exclude_file, update_exclude
from utils.roles.custom import MARKER_FILE, MARKER_HEADER

from ._fixtures import write

ROLE = "web-app-quality-check"


def _read(path: Path) -> str:
    with path.open(encoding="utf-8") as handle:
        return handle.read()


def _bytes(path: Path) -> bytes:
    with path.open("rb") as handle:
        return handle.read()


class TestExcludeFile(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.checkout = self.root / "core"
        self.checkout.mkdir()

    def test_a_checkout_without_git_has_none(self):
        self.assertIsNone(exclude_file(self.checkout))

    def test_a_clone_uses_its_git_directory(self):
        (self.checkout / ".git").mkdir()
        self.assertEqual(
            self.checkout / ".git" / "info" / "exclude", exclude_file(self.checkout)
        )

    def test_a_linked_worktree_uses_the_common_git_directory(self):
        common = self.root / "main" / ".git"
        linked = common / "worktrees" / "core"
        write(linked / "commondir", "../..\n")
        write(self.checkout / ".git", f"gitdir: {linked}\n")
        self.assertEqual(
            common.resolve() / "info" / "exclude", exclude_file(self.checkout)
        )

    def test_a_pointer_to_a_missing_git_directory_has_none(self):
        missing = self.root / "host-only" / ".git" / "worktrees" / "core"
        write(self.checkout / ".git", f"gitdir: {missing}\n")
        self.assertIsNone(exclude_file(self.checkout))

    def test_a_commondir_naming_a_missing_directory_has_none(self):
        linked = self.root / "linked"
        write(linked / "commondir", "../absent/.git\n")
        write(self.checkout / ".git", f"gitdir: {linked}\n")
        self.assertIsNone(exclude_file(self.checkout))

    def test_a_dangling_pointer_writes_nothing_anywhere(self):
        missing = self.root / "host-only" / ".git"
        write(self.checkout / ".git", f"gitdir: {missing}\n")
        update_exclude(self.checkout / "roles", [ROLE], [])
        self.assertFalse((self.root / "host-only").exists())


def _marked(role: Path) -> None:
    write(role / MARKER_FILE, f"{MARKER_HEADER}\ndirectory: {role.name}\n")


class TestSharedExcludeFile(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.main = root / "main"
        common = self.main / ".git"
        self.other = root / "other"
        write(common / "worktrees" / "other" / "commondir", "../..\n")
        write(common / "worktrees" / "other" / "gitdir", f"{self.other / '.git'}\n")
        write(self.other / ".git", f"gitdir: {common / 'worktrees' / 'other'}\n")
        self.exclude = common / "info" / "exclude"

    def test_clean_in_one_worktree_keeps_the_line_another_still_needs(self):
        _marked(self.other / "roles" / ROLE)
        update_exclude(self.main / "roles", [ROLE], [])
        update_exclude(self.main / "roles", [], [ROLE])
        self.assertEqual(f"/roles/{ROLE}/\n", _read(self.exclude))

    def test_a_relative_worktree_gitdir_resolves_against_its_entry(self):
        write(
            self.main / ".git" / "worktrees" / "other" / "gitdir",
            "../../../../other/.git\n",
        )
        _marked(self.other / "roles" / ROLE)
        update_exclude(self.main / "roles", [ROLE], [])
        update_exclude(self.main / "roles", [], [ROLE])
        self.assertEqual(f"/roles/{ROLE}/\n", _read(self.exclude))

    def test_the_line_goes_once_no_worktree_holds_the_role(self):
        update_exclude(self.other / "roles", [ROLE], [])
        update_exclude(self.other / "roles", [], [ROLE])
        self.assertEqual("", _read(self.exclude))


class TestUpdateExclude(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.checkout = Path(tmp.name)
        (self.checkout / ".git").mkdir()
        self.roles = self.checkout / "roles"
        self.exclude = self.checkout / ".git" / "info" / "exclude"

    def test_adding_creates_the_file_with_one_anchored_line(self):
        update_exclude(self.roles, [ROLE], ())
        self.assertEqual(f"/roles/{ROLE}/\n", _read(self.exclude))

    def test_adding_twice_writes_the_line_once(self):
        update_exclude(self.roles, [ROLE, ROLE], ())
        update_exclude(self.roles, [ROLE], ())
        self.assertEqual(f"/roles/{ROLE}/\n", _read(self.exclude))

    def test_removing_keeps_every_foreign_line(self):
        write(self.exclude, "# own\n*.swp\n")
        update_exclude(self.roles, [ROLE], ())
        update_exclude(self.roles, (), [ROLE])
        self.assertEqual("# own\n*.swp\n", _read(self.exclude))

    def test_removing_an_absent_line_changes_nothing(self):
        write(self.exclude, f"/roles/{ROLE}\n")
        update_exclude(self.roles, (), [ROLE])
        self.assertEqual(f"/roles/{ROLE}\n", _read(self.exclude))

    def test_a_concurrent_writer_holding_the_lock_loses_no_line(self):
        write(self.exclude, "/roles/web-app-a/\n")
        with self.exclude.open("r+", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            writer = threading.Thread(
                target=update_exclude, args=(self.roles, [ROLE], ())
            )
            writer.start()
            writer.join(timeout=0.3)
            waited = writer.is_alive()
            held.write("/roles/web-app-a/\n/roles/web-app-b/\n")
            held.flush()
        writer.join()
        self.assertTrue(waited)
        self.assertEqual(
            f"/roles/web-app-a/\n/roles/web-app-b/\n/roles/{ROLE}/\n",
            _read(self.exclude),
        )

    def test_a_present_line_rewrites_no_line_ending(self):
        line = f"/roles/{ROLE}/".encode()
        for content in (b"*.swp\n" + line, b"*.swp\r\n" + line + b"\r\n"):
            with self.subTest(content=content):
                self.exclude.parent.mkdir(exist_ok=True)
                self.exclude.write_bytes(content)
                update_exclude(self.roles, [ROLE], ())
                self.assertEqual(content, _bytes(self.exclude))

    def test_a_line_is_added_after_a_last_line_without_newline(self):
        write(self.exclude, "*.swp")
        update_exclude(self.roles, [ROLE], ())
        self.assertEqual(f"*.swp\n/roles/{ROLE}/\n", _read(self.exclude))

    def test_bytes_that_are_no_utf8_survive_an_update(self):
        self.exclude.parent.mkdir(exist_ok=True)
        self.exclude.write_bytes(b"# caf\xe9\n")
        update_exclude(self.roles, [ROLE], ())
        update_exclude(self.roles, [], [ROLE])
        self.assertEqual(b"# caf\xe9\n", _bytes(self.exclude))

    def test_without_git_nothing_is_written(self):
        (self.checkout / ".git").rmdir()
        update_exclude(self.roles, [ROLE], ())
        self.assertFalse((self.checkout / ".git").exists())


if __name__ == "__main__":
    unittest.main()
