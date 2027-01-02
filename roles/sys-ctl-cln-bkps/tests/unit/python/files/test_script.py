from __future__ import annotations

import io
import itertools
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from utils.recovery import layout

from . import PROJECT_ROOT


def _resolved_repo_root() -> Path:
    """Repository root resolution for the script-under-test path.

    The ``INFINITO_REPO_ROOT`` env var still wins when explicitly set
    (used by some CI fixtures); otherwise the canonical ``PROJECT_ROOT``
    constant from the package ``__init__.py`` is returned.
    """
    env = os.environ.get("INFINITO_REPO_ROOT")  # nocheck: test-fixture
    if env:
        return Path(env).expanduser().resolve()
    return PROJECT_ROOT


SCRIPT_PATH = _resolved_repo_root() / "roles/sys-ctl-cln-bkps/files/python/script.py"


def _fake_psutil(percent: int) -> ModuleType:
    """Create a fake psutil module with disk_usage()."""
    fake = ModuleType("psutil")
    fake.disk_usage = lambda _: SimpleNamespace(percent=percent)
    return fake


class TestSysCtlClnBkpsScript(unittest.TestCase):
    def _run_script(
        self,
        argv: list[str],
        disk_percent: int,
        listdir_map: dict[str, list[str]],
        time_source: object = None,
    ) -> tuple[str, object]:
        """
        Execute the script as __main__ with provided argv, returning stdout and rmtree mock.
        Fully mocks psutil and os.listdir so the test does not depend on system packages or FS.

        Args:
            time_source: iterable of monotonically rising values for time.time(); when
                omitted the clock is frozen at 0, which lets the script's own hour-long
                time limit never trigger.
        """
        if not SCRIPT_PATH.is_file():
            raise FileNotFoundError(
                f"script.py not found at expected path: {SCRIPT_PATH} (repo_root={_resolved_repo_root()})"
            )

        fake_psutil = _fake_psutil(disk_percent)

        def listdir_side_effect(path: str) -> list[str]:
            return listdir_map.get(path, [])

        time_patch = (
            patch("time.time", return_value=0)
            if time_source is None
            else patch("time.time", side_effect=time_source)
        )

        buf = io.StringIO()
        with (
            patch.dict(sys.modules, {"psutil": fake_psutil}),
            patch.object(sys, "argv", argv),
            patch("os.listdir", side_effect=listdir_side_effect),
            patch("shutil.rmtree") as rmtree_mock,
            time_patch,
            redirect_stdout(buf),
        ):
            runpy.run_path(str(SCRIPT_PATH), run_name="__main__")

        return buf.getvalue(), rmtree_mock

    def test_exits_immediately_when_disk_usage_below_threshold(self) -> None:
        """
        If disk usage is already <= threshold, the while-loop must not run.
        Script should print final usage and finish message.
        """
        backup_dir = os.environ["INFINITO_DIR_BACKUPS"]
        argv = [
            "script.py",
            "--maximum-backup-size-percent",
            "75",
            "--backups-folder-path",
            backup_dir,
        ]

        out, rmtree_mock = self._run_script(
            argv=argv,
            disk_percent=10,
            listdir_map={backup_dir: []},
        )

        self.assertIn("Cleaning up finished.", out)
        self.assertIn(f"% of disk {backup_dir} are used", out)
        rmtree_mock.assert_not_called()

    def test_breaks_when_no_versions_found_even_if_disk_usage_high(self) -> None:
        """
        Regression test for the busy-loop:
        If disk usage is above threshold but no backup structure exists,
        average_version_directories_per_application() returns 0 and the script
        must break out.
        """
        backup_dir = os.environ["INFINITO_DIR_BACKUPS"]
        argv = [
            "script.py",
            "--maximum-backup-size-percent",
            "75",
            "--backups-folder-path",
            backup_dir,
        ]

        out, rmtree_mock = self._run_script(
            argv=argv,
            disk_percent=90,
            listdir_map={
                backup_dir: [],
            },
        )

        self.assertIn("Delete Iteration: 1", out)
        self.assertIn(
            "No backup versions found to delete (average_version_directories=0). Exiting.",
            out,
        )
        self.assertIn("Cleaning up finished.", out)
        rmtree_mock.assert_not_called()

    def test_stops_when_a_pass_cannot_delete_anything(self) -> None:
        """
        Regression test for the busy-loop in its surviving shape:
        every application holds exactly one version, which is_directory_deletable()
        always skips as the last one, so average_version_directories is 1 and the
        `average <= 0` break never fires. The disk stays above the threshold no
        matter how often the pass repeats, so a pass that deletes nothing must end it.
        """
        backup_dir = os.environ["INFINITO_DIR_BACKUPS"]
        argv = [
            "script.py",
            "--maximum-backup-size-percent",
            "75",
            "--backups-folder-path",
            backup_dir,
        ]
        host_path = str(Path(backup_dir) / "host1")
        versions_path = str(Path(host_path) / "app1")
        original_is_dir = Path.is_dir

        def fake_is_dir(self: Path) -> bool:
            if str(self).startswith(backup_dir):
                return True
            return original_is_dir(self)

        with patch("pathlib.Path.is_dir", fake_is_dir):
            out, rmtree_mock = self._run_script(
                argv=argv,
                disk_percent=90,
                listdir_map={
                    backup_dir: ["host1"],
                    host_path: ["app1"],
                    versions_path: ["20260810012433"],
                    versions_path + "/": ["20260810012433"],
                },
                time_source=itertools.count(0, 100),
            )

        self.assertIn(f"{versions_path}/20260810012433 contains the last version", out)
        self.assertIn("No deletable backup version", out)
        self.assertIn("Cleaning up finished.", out)
        self.assertIn("Delete Iteration: 1", out)
        self.assertNotIn("Delete Iteration: 2", out)
        rmtree_mock.assert_not_called()


class TestKeptVersions(unittest.TestCase):
    """The clean-up on a disk that stays full, until it finds nothing to delete."""

    def _left_over(self, versions: dict[str, bool]) -> list[str]:
        """Run the script over one application and name what it leaves.

        Args:
            versions: whether each version carries the stamp of a whole backup.
        """
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        application = root / "host1" / "app1"
        for version, whole in versions.items():
            (application / version).mkdir(parents=True)
            if whole:
                (application / version / layout.STAMP_FILE).touch()
        argv = ["script.py", "--maximum-backup-size-percent", "75"]
        unused = subprocess.CompletedProcess([], 1)
        with (
            patch.dict(sys.modules, {"psutil": _fake_psutil(90)}),
            patch.object(sys, "argv", [*argv, "--backups-folder-path", str(root)]),
            patch("subprocess.run", return_value=unused),
            redirect_stdout(io.StringIO()),
        ):
            runpy.run_path(str(SCRIPT_PATH), run_name="__main__")
        return sorted(path.name for path in application.iterdir())

    def test_the_last_whole_backup_survives_newer_ones_that_are_not(self) -> None:
        versions = {"1": True, "2": True, "3": False, "4": False, "5": False}
        self.assertEqual(self._left_over(versions), ["2", "5"])

    def test_only_the_newest_stays_when_it_is_whole(self) -> None:
        self.assertEqual(self._left_over({"1": True, "2": False, "3": True}), ["3"])

    def test_only_the_newest_stays_when_none_is_whole(self) -> None:
        self.assertEqual(self._left_over({"1": False, "2": False}), ["2"])


if __name__ == "__main__":
    unittest.main()
