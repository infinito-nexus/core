from __future__ import annotations

import importlib
import os
import pwd
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

_unit = importlib.import_module(
    "roles.web-app-snipe-it.tests.unit.python.tasks.test_06_rbac"
)
_converge_script = _unit._converge_script


def _run_converge(owner: str, log: Path, cache: Path) -> subprocess.CompletedProcess:
    """
    Args:
      owner: the user the converge must hand the log and the cache to.
      log: path of the LDAP log inside the container.
      cache: path of the file cache the CLI and the web process share.

    Returns:
      The finished converge script.
    """
    return subprocess.run(
        ["sh", "-s", "--", owner, str(log), str(cache)],
        input=read_text(str(_converge_script())),
        capture_output=True,
        text=True,
        check=False,
    )


class TestLdapLogConverge(unittest.TestCase):
    def test_an_absent_log_and_cache_are_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            finished = _run_converge(
                "nobody", Path(directory) / "ldap.log", Path(directory) / "cache"
            )
        self.assertEqual((0, ""), (finished.returncode, finished.stdout))

    def test_a_log_and_cache_the_web_user_owns_report_no_change(self) -> None:
        owner = pwd.getpwuid(os.getuid()).pw_name
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "ldap.log"
            log.touch()
            lock = Path(directory) / "cache" / "08" / "21"
            lock.mkdir(parents=True)
            (lock / "0821c2ca").touch()
            finished = _run_converge(owner, log, Path(directory) / "cache")
        self.assertEqual((0, ""), (finished.returncode, finished.stdout))

    def test_negative_control_a_log_another_user_owns_is_chowned(self) -> None:
        stranger = "snipe-it-web-user-that-does-not-exist"
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "ldap.log"
            log.touch()
            finished = _run_converge(stranger, log, Path(directory) / "cache")
        self.assertNotEqual(0, finished.returncode)
        self.assertIn(stranger, finished.stderr)

    def test_negative_control_a_cache_entry_another_user_owns_is_chowned(
        self,
    ) -> None:
        stranger = "snipe-it-web-user-that-does-not-exist"
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "cache" / "08" / "21"
            lock.mkdir(parents=True)
            finished = _run_converge(
                stranger, Path(directory) / "ldap.log", Path(directory) / "cache"
            )
        self.assertNotEqual(0, finished.returncode)
        self.assertIn(stranger, finished.stderr)


if __name__ == "__main__":
    unittest.main()
