from __future__ import annotations

import errno
import io
import itertools
import json
import os
import runpy
import shutil
import signal
import sys
import tempfile
import tracemalloc
import unittest
from contextlib import redirect_stdout
from functools import partial
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.recovery.layout import STAMP_FILE
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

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


ROLE = _resolved_repo_root() / "roles/sys-ctl-cln-bkps"
SCRIPT_PATH = ROLE / "files/python/script.py"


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
            "--maximum-percent-with-spared",
            "80",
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
            "--maximum-percent-with-spared",
            "80",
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
            "--maximum-percent-with-spared",
            "80",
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

        self.assertIn("contains the last version of the backup. Skipped.", out)
        self.assertIn("No deletable backup version", out)
        self.assertIn("Cleaning up finished.", out)
        self.assertIn("Delete Iteration: 1", out)
        self.assertNotIn("Delete Iteration: 2", out)
        rmtree_mock.assert_not_called()


WHOLE = json.dumps({"volumes": {"a": {}}, "failed": {}})
GAP = json.dumps({"volumes": {"a": {}}, "failed": {"b": "no room"}})
DOCKER = json.dumps({"schema": 1, "volumes": {"a": {"dumped": False}}})
FILES = ["data", "manifest.json"]
MANY = 3000


def taken(paths: list[Path]) -> int:
    return 512 * sum(path.lstat().st_blocks for path in paths)


def unit_command(backups: Path) -> list[str]:
    """
    Args:
        backups: the folder of all backups.

    Returns:
        What the unit of the role starts.
    """
    load = partial(DataLoader().load_from_file, trusted_as_template=True)
    variables = {
        **load(str(PROJECT_ROOT / "group_vars/all/15_storage.yml")),
        **load(str(ROLE / ROLE_FILE_VARS_MAIN)),
        "system_service_script_exec": "script.py",
        "DIR_BACKUPS": str(backups),
    }
    (command,) = [
        task["vars"]["system_service_tpl_exec_start"]
        for task in load(str(ROLE / "tasks/00_core.yml"))
        if "system_service_tpl_exec_start" in task.get("vars", {})
    ]
    return Templar(loader=DataLoader(), variables=variables).template(command).split()


class TestWhatIsKept(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "backups"
        self.said = io.StringIO()

    def add(self, repository: str, versions: dict[str, str | None]) -> None:
        """
        Args:
            repository: the folder of one kind of backup.
            versions: the text of ``manifest.json`` by the name of each version,
                None for a version without one.
        """
        for name, manifest in versions.items():
            folder = self.root / "host" / repository / name
            folder.mkdir(parents=True)
            (folder / "data").write_bytes(b"x" * 2**20)
            if manifest is not None:
                (folder / "manifest.json").write_text(manifest)

    def blocks(self) -> int:
        states = [path.lstat() for path in self.root.glob("*/*/*/*")]
        return 512 * sum({state.st_ino: state.st_blocks for state in states}.values())

    def clean_up(self, room: int, held: str) -> dict[str, list[str]]:
        """
        Args:
            room: how many versions fill the disk.
            held: the repository and the version that a program holds open, empty
                for none.

        Returns:
            The versions that the unit of the role leaves, by repository.
        """

        def disk_usage(_path: str) -> SimpleNamespace:
            total, used = room * 2**20 * 1.02, self.blocks()
            percent = round(100 * used / total, 1)
            return SimpleNamespace(percent=percent, used=used, free=total - used)

        def lsof(command: list[str], **_options: object) -> SimpleNamespace:
            return SimpleNamespace(returncode=not command[1].endswith(f"/{held}"))

        psutil = ModuleType("psutil")
        psutil.disk_usage = disk_usage
        with (
            patch.dict(sys.modules, {"psutil": psutil}),
            patch.object(sys, "argv", unit_command(self.root)),
            patch("subprocess.run", side_effect=lsof),
            redirect_stdout(self.said),
        ):
            self.script = runpy.run_path(str(SCRIPT_PATH), run_name="__main__")
        return {
            folder.name: sorted(path.name for path in folder.iterdir())
            for folder in (self.root / "host").iterdir()
        }

    def test_the_newest_complete_version_outlives_newer_ones_with_a_gap(self) -> None:
        for number, (versions, left) in enumerate(
            (
                ({"1": WHOLE, "2": WHOLE, "3": GAP, "4": GAP}, ["2", "4"]),
                ({"1": WHOLE, "2": GAP, "3": GAP, "4": GAP}, ["1", "4"]),
                ({"1": WHOLE, "2": GAP, "3": WHOLE}, ["3"]),
                ({"1": GAP, "2": GAP, "3": GAP}, ["3"]),
                ({"1": WHOLE, "2": WHOLE, "3": "{"}, ["2", "3"]),
            )
        ):
            with self.subTest(versions=versions):
                self.add(str(number), versions)
                self.assertEqual(self.clean_up(room=1, held="")[str(number)], left)

    def test_a_version_that_stays_costs_no_other_one(self) -> None:
        for why, first, held in (("whole", WHOLE, ""), ("held", GAP, "cluster/1")):
            with self.subTest(why=why):
                self.root = self.root.with_name(why)
                self.add("cluster", {"1": first, "2": GAP, "3": GAP, "4": GAP})
                self.add("docker", dict.fromkeys(("1", "2", "3", "4"), DOCKER))
                left = {"cluster": ["1", "2", "3", "4"], "docker": ["2", "3", "4"]}
                for _night in range(3):
                    self.assertEqual(self.clean_up(room=9, held=held), left)
                self.add("cluster", {"5": WHOLE})
                left = {"cluster": ["2", "3", "4", "5"], "docker": ["2", "3", "4"]}
                self.assertEqual(self.clean_up(room=10, held=""), left)

    def test_a_copy_of_a_spared_version_is_a_version_like_others(self) -> None:
        self.add("app", {"1": WHOLE, "2": GAP, "3": GAP})
        self.assertEqual(self.clean_up(room=1, held=""), {"app": ["1", "3"]})
        app = self.root / "host" / "app"
        (app / "1").rename(app / "original")
        shutil.copytree(app / "original", app / "1")
        shutil.rmtree(app / "original")
        self.add("app", {"4": WHOLE})
        self.add("docker", dict.fromkeys(("1", "2", "3", "4", "5", "6"), DOCKER))
        left = {"app": ["1", "3", "4"], "docker": ["4", "5", "6"]}
        self.assertEqual(self.clean_up(room=10, held=""), left)

    def test_what_spared_versions_share_costs_no_other_one(self) -> None:
        self.add("app", {"1": WHOLE, "2": GAP, "3": GAP})
        app = self.root / "host" / "app"
        (app / "2" / "data").unlink()
        (app / "2" / "data").hardlink_to(app / "1" / "data")
        self.add("docker", dict.fromkeys(("1", "2", "3", "4"), DOCKER))
        left = {"app": ["1", "2", "3"], "docker": ["4"]}
        self.assertEqual(self.clean_up(room=5, held="app/2"), left)
        self.add("docker", {"5": DOCKER})
        left["docker"].append("5")
        self.assertEqual(self.clean_up(room=5, held="app/2"), left)

    def test_a_disk_without_room_for_a_file_is_cleaned_up_all_the_same(self) -> None:
        opened = os.open

        def refuse(path: str, flags: int, *more: int, **options: int) -> int:
            if flags & os.O_CREAT:
                raise OSError(errno.ENOSPC, "No space left on device")
            return opened(path, flags, *more, **options)

        self.add("app", {"1": WHOLE, "2": GAP, "3": GAP})
        with patch("os.open", refuse):
            self.assertEqual(self.clean_up(room=1, held=""), {"app": ["1", "3"]})

    def test_a_spared_version_lets_older_ones_go_before_the_disk_is_full(self) -> None:
        self.add("app", {"1": WHOLE, **dict.fromkeys("234567", GAP)})
        for _night in range(2):
            left = {"app": ["1", "3", "4", "5", "6", "7"]}
            self.assertEqual(self.clean_up(room=8, held=""), left)

    def test_a_disk_that_refuses_the_mark_is_cleaned_up_all_the_same(self) -> None:
        self.add("app", {"1": WHOLE, "2": GAP, "3": GAP, "4": GAP})
        self.add("docker", dict.fromkeys(("1", "2", "3"), DOCKER))
        refusal = OSError(errno.EPERM, "Operation not permitted")
        with patch("os.link", side_effect=refusal):
            left = {"app": ["1", "4"], "docker": ["3"]}
            self.assertEqual(self.clean_up(room=3, held=""), left)
        said = self.said.getvalue()
        self.assertEqual(said.count(f"{self.root}/host/app/1 is spared without"), 1)
        self.assertEqual(sorted(os.listdir(self.root / "host/app/1")), FILES)

    def test_a_size_holds_what_a_deletion_frees(self) -> None:
        self.add("app", {"1": WHOLE, "2": WHOLE})
        self.clean_up(room=100, held="")
        size_of = self.script["size_of"]
        one, two = (self.root / "host" / "app" / name for name in "12")
        (one / "deep").mkdir()
        (one / "deep" / "again").hardlink_to(one / "data")
        (one / "near").symlink_to("deep")
        (one / "far").symlink_to("x" * 200)
        own = [one, one / "deep", one / "near", one / "far", one / "manifest.json"]
        self.assertEqual(size_of([one]), taken([*own, one / "data"]))
        (two / "shared").hardlink_to(one / "data")
        self.assertEqual(size_of([one]), taken(own))
        every = [*own, one / "data", two, two / "data", two / "manifest.json"]
        self.assertEqual(size_of([one, two]), taken(every))

    def test_a_size_needs_little_memory(self) -> None:
        self.add("app", {"1": None})
        self.clean_up(room=100, held="")
        version = self.root / "host" / "app" / "1"
        for number in range(MANY):
            path = version / str(number % 30) / str(number)
            path.parent.mkdir(exist_ok=True)
            path.touch()
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.script["size_of"]([version])
        self.assertLess(tracemalloc.get_traced_memory()[1], 100 * MANY)

    def test_what_keeps_the_disk_above_the_limit_is_named(self) -> None:
        self.add("app", {"1": WHOLE, "2": GAP, "3": GAP})
        for room, is_named in ((1, True), (4, False)):
            with self.subTest(room=room):
                self.said = io.StringIO()
                self.assertEqual(self.clean_up(room, held=""), {"app": ["1", "3"]})
                line = f"{self.root}/host/app/1 is still needed and keeps the disk"
                self.assertEqual(line in self.said.getvalue(), is_named)

    def test_a_mark_on_the_newest_version_does_not_count(self) -> None:
        self.add("app", {"1": GAP})
        self.add("docker", dict.fromkeys(("1", "2", "3", "4"), DOCKER))
        newest = self.root / "host" / "app" / "1"
        (newest / f".spared-{newest.stat().st_ino}").touch()
        left = {"app": ["1"], "docker": ["4"]}
        self.assertEqual(self.clean_up(room=6, held=""), left)

    def test_a_manifest_that_is_a_link_or_too_large_protects_nothing(self) -> None:
        for case in ("link", "size"):
            with self.subTest(case=case):
                self.add(case, dict.fromkeys(("1", "2", "3"), None))
                manifest = self.root / "host" / case / "1" / "manifest.json"
                if case == "link":
                    (self.root.parent / "manifest.json").write_text(WHOLE)
                    manifest.symlink_to(self.root.parent / "manifest.json")
                else:
                    manifest.write_text(json.dumps({"failed": {}, "x": "x" * 2**22}))
                self.assertEqual(self.clean_up(room=1, held="")[case], ["3"])

    def test_other_backups_keep_their_newest_version_only(self) -> None:
        for number, manifest in enumerate(
            (None, DOCKER, "{", "[]", '{"name": "a web app"}', "[" * 10**6)
        ):
            with self.subTest(manifest=(manifest or "")[:20]):
                self.add(str(number), dict.fromkeys(("1", "2", "3"), manifest))
                self.assertEqual(self.clean_up(room=1, held="")[str(number)], ["3"])

    def test_a_stamp_makes_a_version_without_the_field_complete(self) -> None:
        for number, (stamped, left) in enumerate(
            (("12", ["2", "5"]), ("13", ["3", "5"]), ("125", ["5"]), ("", ["5"]))
        ):
            with self.subTest(stamped=stamped):
                repository = f"docker{number}"
                self.add(repository, dict.fromkeys("12345", DOCKER))
                for version in stamped:
                    path = self.root / "host" / repository / version / STAMP_FILE
                    path.touch()
                self.assertEqual(self.clean_up(room=1, held="")[repository], left)

    def test_a_manifest_that_never_ends_is_not_read(self) -> None:
        self.add("app", dict.fromkeys(("1", "2"), None))
        os.mkfifo(self.root / "host" / "app" / "2" / "manifest.json")
        ending = signal.signal(signal.SIGALRM, lambda *_: self.fail("it was read"))
        self.addCleanup(signal.signal, signal.SIGALRM, ending)
        self.addCleanup(signal.alarm, 0)
        signal.alarm(10)
        self.assertEqual(self.clean_up(room=1, held=""), {"app": ["2"]})


if __name__ == "__main__":
    unittest.main()
