# covers: ansible.cfg meta/distros.yml
from __future__ import annotations

import errno
import os
import signal
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

from ansible.config.manager import resolve_path

from cli.administration.deploy.dedicated.log import (
    _trusted_accounts,
    default_log_path,
    log_path,
    open_private_log,
)

LOG_MODULE = "cli.administration.deploy.dedicated.log"


class TestOpenPrivateLog(unittest.TestCase):
    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.log = Path(held.name) / "deploy.log"

    def _mode(self, path: Path) -> int:
        return path.stat().st_mode & 0o777

    def test_a_new_log_belongs_to_its_owner_alone(self) -> None:
        self.assertEqual(0, open_private_log(str(self.log)))
        self.assertEqual(0o600, self._mode(self.log))

    def test_an_older_open_log_is_closed_and_kept(self) -> None:
        self.log.write_text("earlier run\n", encoding="utf-8")
        self.log.chmod(0o644)
        self.assertEqual(12, open_private_log(str(self.log)))
        self.assertEqual(0o600, self._mode(self.log))
        self.assertEqual(12, self.log.stat().st_size)

    def test_a_link_in_place_of_the_log_is_refused(self) -> None:
        target = self.log.with_name("target")
        target.write_text("other file\n", encoding="utf-8")
        target.chmod(0o644)
        self.log.symlink_to(target)
        with self.assertRaises(OSError):
            open_private_log(str(self.log))
        self.assertEqual(0o644, self._mode(target))

    def test_the_log_of_another_account_is_refused(self) -> None:
        self.log.write_text("planted\n", encoding="utf-8")
        self.log.chmod(0o666)
        with (
            unittest.mock.patch("os.geteuid", return_value=self.log.stat().st_uid + 1),
            self.assertRaises(PermissionError),
        ):
            open_private_log(str(self.log))
        self.assertEqual(0o666, self._mode(self.log))

    def test_a_second_name_of_another_file_is_refused(self) -> None:
        target = self.log.with_name("target")
        target.write_text("other file\n", encoding="utf-8")
        target.chmod(0o644)
        self.log.hardlink_to(target)
        with self.assertRaises(PermissionError):
            open_private_log(str(self.log))
        self.assertEqual(0o644, self._mode(target))

    def test_a_pipe_is_refused_with_and_without_a_reader(self) -> None:
        os.mkfifo(self.log)
        previous = signal.signal(
            signal.SIGALRM, lambda *_: self.fail("the open waits for a reader")
        )
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        self.addCleanup(signal.alarm, 0)
        signal.alarm(5)
        with self.assertRaises(OSError) as refused:
            open_private_log(str(self.log))
        self.assertEqual(errno.ENXIO, refused.exception.errno)
        reader = os.open(self.log, os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(reader), self.assertRaises(PermissionError):
            open_private_log(str(self.log))

    def test_two_accounts_share_no_default_log(self) -> None:
        with unittest.mock.patch("os.geteuid", side_effect=[0, 1000]):
            self.assertNotEqual(default_log_path(), default_log_path())

    def test_the_log_is_the_file_ansible_writes_to(self) -> None:
        for named in ("~/a.log", "$HOME/a.log", "logs/../a.log", "/var/log/a.log", ""):
            with (
                self.subTest(named=named),
                unittest.mock.patch.dict(
                    "os.environ", {"ANSIBLE_LOG_PATH": named, "HOME": "/home/someone"}
                ),
            ):
                self.assertEqual(
                    resolve_path(named or default_log_path(), basedir="/repo"),
                    log_path("/repo"),
                )

    def test_the_log_may_name_the_folder_ansible_starts_in(self) -> None:
        named = "{{CWD}}/a.log"
        with (
            unittest.mock.patch.dict("os.environ", {"ANSIBLE_LOG_PATH": named}),
            unittest.mock.patch("os.getcwd", return_value="/repo"),
        ):
            self.assertEqual(resolve_path(named), log_path("/repo"))

    def test_a_device_keeps_its_mode(self) -> None:
        before = self._mode(Path("/dev/null"))
        self.assertEqual(0, open_private_log("/dev/null"))
        self.assertEqual(before, self._mode(Path("/dev/null")))


class TestFolderOfTheLog(unittest.TestCase):
    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.root = Path(held.name)
        self.folder = self.root / "logs"
        self.addCleanup(os.umask, os.umask(0))

    def _refused(self, log: Path) -> None:
        with self.assertRaisesRegex(PermissionError, "other accounts can replace"):
            open_private_log(str(log))
        self.assertFalse(log.exists())

    def test_a_missing_folder_is_created_for_the_owner_alone(self) -> None:
        log = self.folder / "deep" / "deploy.log"
        self.assertEqual(0, open_private_log(str(log)))
        for made in (self.folder, log.parent):
            self.assertEqual(0o700, made.stat().st_mode & 0o7777)

    def test_a_folder_everyone_changes_is_refused(self) -> None:
        self.folder.mkdir(mode=0o777)
        self._refused(self.folder / "deploy.log")
        (self.folder / "own").mkdir(mode=0o700)
        self._refused(self.folder / "own" / "deploy.log")
        self._refused(self.folder / "missing" / "deploy.log")
        self.assertFalse((self.folder / "missing").exists())

    def test_a_link_leads_to_no_folder_everyone_changes(self) -> None:
        self.folder.mkdir(mode=0o777)
        (self.folder / "own").mkdir(mode=0o700)
        (self.root / "link").symlink_to(self.folder / "own")
        self._refused(self.root / "link" / "deploy.log")

    def test_a_folder_where_everyone_replaces_only_own_files_is_accepted(self) -> None:
        self.folder.mkdir()
        self.folder.chmod(0o1777)
        self.assertEqual(0, open_private_log(str(self.folder / "deploy.log")))

    def test_the_folder_of_another_account_is_refused(self) -> None:
        self.folder.mkdir(mode=0o755)
        with unittest.mock.patch(
            f"{LOG_MODULE}._trusted_accounts",
            return_value={self.folder.stat().st_uid + 1},
        ):
            self._refused(self.folder / "deploy.log")

    def test_the_group_of_a_folder_may_hold_this_account_alone(self) -> None:
        self.folder.mkdir(mode=0o775)
        gid = self.folder.stat().st_gid
        me = SimpleNamespace(pw_name="me", pw_uid=os.geteuid(), pw_gid=gid)
        other = SimpleNamespace(
            pw_name="other", pw_uid=os.geteuid() + 1, pw_gid=gid + 1
        )
        for named, accepted in (([], True), (["me"], True), (["other"], False)):
            with (
                self.subTest(named=named),
                unittest.mock.patch("pwd.getpwall", return_value=[me, other]),
                unittest.mock.patch(
                    "grp.getgrgid", return_value=SimpleNamespace(gr_mem=named)
                ),
            ):
                log = self.folder / f"{len(named)}-{accepted}.log"
                if accepted:
                    self.assertEqual(0, open_private_log(str(log)))
                else:
                    self._refused(log)

    def test_accounts_outside_of_a_user_namespace_are_told_from_named_ones(
        self,
    ) -> None:
        unmapped = self.root / "overflowuid"
        unmapped.write_text("65534\n", encoding="utf-8")
        for number, (mapped, known) in enumerate(
            (("0 0 4294967295", False), ("1000 1000 1", True))
        ):
            uid_map = self.root / f"uid_map-{number}"
            uid_map.write_text(f"{mapped}\n", encoding="utf-8")
            with (
                self.subTest(mapped=mapped),
                unittest.mock.patch(f"{LOG_MODULE}.UID_MAP", uid_map),
                unittest.mock.patch(f"{LOG_MODULE}.UNMAPPED_UID", unmapped),
                unittest.mock.patch("os.geteuid", return_value=1000),
            ):
                self.assertEqual(
                    {0, 1000} | ({65534} if known else set()),
                    _trusted_accounts(),
                )


if __name__ == "__main__":
    unittest.main()
