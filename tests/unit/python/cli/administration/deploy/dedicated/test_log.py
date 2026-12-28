# covers: ansible.cfg meta/distros.yml
from __future__ import annotations

import errno
import os
import signal
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ansible.config.manager import resolve_path

from cli.administration.deploy.dedicated.log import (
    default_log_path,
    log_path,
    open_private_log,
)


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

    def test_a_device_keeps_its_mode(self) -> None:
        before = self._mode(Path("/dev/null"))
        self.assertEqual(0, open_private_log("/dev/null"))
        self.assertEqual(before, self._mode(Path("/dev/null")))


if __name__ == "__main__":
    unittest.main()
