# covers: roles/svc-db-postgres/files/python/cluster.py roles/svc-db-postgres/files/python/move.py
from __future__ import annotations

import contextlib
import errno
import filecmp
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache.files import read_text

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from types import ModuleType

STAGE = "19/docker.moving"


def _load(name: str) -> ModuleType:
    path = PROJECT_ROOT / "roles/svc-db-postgres/files/python" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"svc_db_postgres_{name}", str(path))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cluster = _load("cluster")
move = _load("move")


def make_cluster(root: Path, rel: str, version: str) -> Path:
    path = root / rel
    (path / "global").mkdir(parents=True)
    (path / "base").mkdir()
    (path / "PG_VERSION").write_text(f"{version}\n", encoding="utf-8")
    (path / "global" / "pg_control").write_bytes(b"control")
    return path


def differences(left: Path, right: Path) -> list[str]:
    """Args:
        left: a directory.
        right: a directory.

    Returns:
        Every path below them that is missing or different on one side.
    """
    found = []
    pairs = [filecmp.dircmp(left, right, ignore=[], hide=[])]
    while pairs:
        pair = pairs.pop()
        found += [*pair.left_only, *pair.right_only, *pair.diff_files]
        pairs += pair.subdirs.values()
    return found


class MoveCase(unittest.TestCase):
    free = 2**40

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "_data"
        self.root.mkdir()
        usage = mock.patch.object(
            move.shutil,
            "disk_usage",
            side_effect=lambda _path: mock.Mock(free=self.free),
        )
        usage.start()
        self.addCleanup(usage.stop)

    def plan(self) -> dict[str, Any]:
        return {"root": str(self.root), **cluster.detect(self.root, 19)}

    def snapshot(self) -> Path:
        copy = self.base / "snapshot"
        shutil.copytree(self.root, copy)
        return copy

    def copy(self) -> tuple[dict[str, Any], list[str]]:
        """Returns:
        What the copy step answers and the command line of its cp.
        """
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(move.subprocess, "run", return_value=done) as run:
            result = move.copy_cluster(self.plan())
        return result, run.call_args.args[0]


class TestOpenMove(MoveCase):
    def test_makes_an_empty_directory_and_touches_nothing_else(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        before = self.snapshot()
        result = move.open_move(self.plan())
        stage = self.root / STAGE
        self.assertEqual(
            result, {"stage": str(stage), "uid": os.getuid(), "gid": os.getgid()}
        )
        self.assertEqual(list(stage.iterdir()), [])
        self.assertEqual(differences(before, self.root), ["19"])

    def test_replaces_what_an_earlier_move_left(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        make_cluster(self.root, f"{STAGE}/new", "19")
        move.open_move(self.plan())
        self.assertEqual(list((self.root / STAGE).iterdir()), [])

    def test_refuses_without_room_and_writes_nothing(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        self.free = 0
        with self.assertRaisesRegex(move.MoveError, "free room"):
            move.open_move(self.plan())
        self.assertEqual([p.name for p in self.root.iterdir()], ["18"])

    def test_room_of_a_root_cluster_leaves_other_majors_out(self) -> None:
        make_cluster(self.root, "", "17")
        plan = self.plan()
        self.free = move.ROOM_FACTOR * move.allocated_bytes(move.cluster_parts(plan))
        make_cluster(self.root, "16/docker", "16")
        os.utime(self.root / "16/docker/global/pg_control", (1_000_000, 1_000_000))
        move.open_move(self.plan())
        self.assertTrue((self.root / STAGE).is_dir())

    def test_a_file_the_running_server_removes_needs_no_room(self) -> None:
        path = make_cluster(self.root, "18/docker", "18")
        parts = [path / "PG_VERSION", path / "pgsql_tmp"]
        self.assertEqual(move.allocated_bytes(parts), move.allocated_bytes(parts[:1]))

    def test_refuses_a_target_directory_that_is_in_use(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        (self.root / "19" / "docker" / "base").mkdir(parents=True)
        with self.assertRaisesRegex(move.MoveError, "19/docker is not empty"):
            move.open_move(self.plan())
        self.assertTrue((self.root / "19" / "docker" / "base").is_dir())

    def test_refuses_a_cluster_with_parts_a_copy_would_share(self) -> None:
        for rel in ("pg_wal", "pg_tblspc/16400"):
            with self.subTest(part=rel):
                self.root = self.base / rel.replace("/", "-")
                part = make_cluster(self.root, "18/docker", "18") / rel
                part.parent.mkdir(exist_ok=True)
                part.symlink_to(self.base)
                with self.assertRaisesRegex(move.MoveError, rel):
                    move.open_move(self.plan())
                self.assertFalse((self.root / "19").exists())

    def test_refuses_a_link_that_leads_out_of_the_volume(self) -> None:
        for name in ("18", "19"):
            with self.subTest(link=name):
                self.root = self.base / f"volume-{name}"
                foreign = self.base / f"foreign-{name}"
                make_cluster(self.root, "17/docker", "17")
                os.utime(self.root / "17/docker/global/pg_control", (1, 1))
                if name == "18":
                    make_cluster(foreign, "docker", "18")
                foreign.mkdir(exist_ok=True)
                (self.root / name).symlink_to(foreign)
                before = sorted(foreign.iterdir())
                with self.assertRaisesRegex(move.MoveError, f"{name} is a link"):
                    move.open_move(self.plan())
                self.assertEqual(before, sorted(foreign.iterdir()))

    def test_a_link_the_server_puts_there_meanwhile_leads_nowhere(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        foreign = self.base / "foreign"
        foreign.mkdir()

        def server(_parts: list[Path]) -> int:
            (self.root / "19").symlink_to(foreign)
            return 0

        with (
            mock.patch.object(move, "allocated_bytes", side_effect=server),
            self.assertRaisesRegex(move.MoveError, "19 is a link"),
        ):
            move.open_move(self.plan())
        self.assertEqual([], list(foreign.iterdir()))


class TestCheckMove(MoveCase):
    def setUp(self) -> None:
        super().setUp()
        make_cluster(self.root, "18/docker", "18")
        self.stage = Path(move.open_move(self.plan())["stage"])

    def test_the_untouched_working_directory_passes(self) -> None:
        self.assertEqual({"checked": str(self.stage)}, move.check_move(self.plan()))

    def test_refuses_a_working_directory_that_became_a_link(self) -> None:
        plan = self.plan()
        self.stage.rename(self.base / "foreign")
        self.stage.symlink_to(self.base / "foreign")
        with self.assertRaisesRegex(move.MoveError, "docker.moving is a link"):
            move.check_move(plan)

    def test_refuses_what_the_server_left_in_it(self) -> None:
        (self.stage / "assets").symlink_to(self.base)
        with self.assertRaisesRegex(move.MoveError, "docker.moving is not empty"):
            move.check_move(self.plan())


class TestCopyCluster(MoveCase):
    def test_copies_every_part_beside_the_old_cluster(self) -> None:
        path = make_cluster(self.root, "18/docker", "18")
        move.open_move(self.plan())
        _, argv = self.copy()
        flag = argv.index("--target-directory")
        self.assertEqual(argv[flag + 1], str(self.root / STAGE / "old"))
        self.assertEqual(
            sorted(argv[flag + 2 :]),
            [str(path / name) for name in ("PG_VERSION", "base", "global")],
        )

    def test_a_root_cluster_is_not_copied_into_itself(self) -> None:
        make_cluster(self.root, "", "17")
        (self.root / "lost+found").mkdir()
        move.open_move(self.plan())
        _, argv = self.copy()
        flag = argv.index("--target-directory")
        self.assertEqual(
            sorted(argv[flag + 2 :]),
            [str(self.root / name) for name in ("PG_VERSION", "base", "global")],
        )

    def test_refuses_a_cluster_no_server_closed(self) -> None:
        path = make_cluster(self.root, "18/docker", "18")
        move.open_move(self.plan())
        (path / "postmaster.pid").write_text("1\n", encoding="utf-8")
        with self.assertRaisesRegex(move.MoveError, "still runs or was killed"):
            self.copy()

    def test_a_failed_copy_names_the_reason(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        move.open_move(self.plan())
        failed = subprocess.CompletedProcess([], 1, "", "No space left on device")
        with (
            mock.patch.object(move.subprocess, "run", return_value=failed),
            self.assertRaisesRegex(move.MoveError, "No space left"),
        ):
            move.copy_cluster(self.plan())

    def test_a_failed_copy_gives_its_room_back_and_leaves_the_mark(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        before = self.snapshot()
        move.open_move(self.plan())
        stage = self.root / STAGE

        def run_full(argv: list[str], **_options: Any) -> Any:
            target = Path(argv[argv.index("--target-directory") + 1])
            (target / "base").mkdir()
            (target / "base" / "1").write_bytes(b"half")
            return subprocess.CompletedProcess(argv, 1, "", "No space left on device")

        with (
            mock.patch.object(move.subprocess, "run", side_effect=run_full),
            self.assertRaisesRegex(move.MoveError, "No space left"),
        ):
            move.copy_cluster(self.plan())
        self.assertEqual([], list(stage.iterdir()))
        self.assertEqual([STAGE], self.plan()["unfinished"])
        self.assertEqual([], differences(before / "18", self.root / "18"))


class TestAdoptMove(MoveCase):
    def setUp(self) -> None:
        super().setUp()
        self.old = make_cluster(self.root, "18/docker", "18")
        self.before = self.snapshot()
        move.open_move(self.plan())
        self.control = self.copy()[0]["control"]

    def test_the_new_cluster_becomes_current_and_the_old_one_stays(self) -> None:
        make_cluster(self.root, f"{STAGE}/new", "19")
        result = move.adopt_move(self.plan(), self.control)
        self.assertEqual(result, {"adopted": str(self.root / "19/docker")})
        plan = self.plan()
        self.assertEqual((plan["state"], plan["ignored"]), ("current", ["18/docker"]))
        self.assertEqual(differences(self.before / "18", self.root / "18"), [])

    def test_the_record_replaces_a_link_and_not_the_file_behind_it(self) -> None:
        make_cluster(self.root, f"{STAGE}/new", "19")
        foreign = self.base / "foreign"
        foreign.write_text("of the host", encoding="utf-8")
        (self.root / "19" / "moved.json").symlink_to(foreign)
        move.adopt_move(self.plan(), self.control)
        self.assertEqual("of the host", read_text(str(foreign)))
        self.assertEqual("current", self.plan()["state"])

    def test_the_copied_configuration_is_on_disk_before_the_cluster_counts(
        self,
    ) -> None:
        new = make_cluster(self.root, f"{STAGE}/new", "19")
        names = ("pg_hba.conf", "pg_ident.conf", "postgresql.auto.conf")
        for name in names:
            (new / name).write_text("of the app\n", encoding="utf-8")
        written = set()

        def fsync(descriptor: int) -> None:
            if not (self.root / "19" / "docker").exists():
                written.add(Path(f"/proc/self/fd/{descriptor}").readlink())

        with mock.patch.object(move.os, "fsync", side_effect=fsync):
            move.adopt_move(self.plan(), self.control)
        self.assertLessEqual({new, *(new / name for name in names)}, written)

    def test_a_flush_that_fails_leaves_the_old_cluster_in_charge(self) -> None:
        make_cluster(self.root, f"{STAGE}/new", "19")
        real = os.fsync

        def fsync(descriptor: int) -> None:
            if stat.S_ISDIR(os.fstat(descriptor).st_mode):
                raise OSError(errno.EIO, "the disk is gone")
            real(descriptor)

        with (
            mock.patch.object(move.os, "fsync", side_effect=fsync),
            self.assertRaisesRegex(OSError, "the disk is gone"),
        ):
            move.adopt_move(self.plan(), self.control)
        plan = self.plan()
        self.assertEqual((plan["state"], plan["source"]), ("upgrade", "18/docker"))

    def test_a_moved_cluster_that_never_served_yields_to_the_old_one(self) -> None:
        make_cluster(self.root, f"{STAGE}/new", "19")
        move.adopt_move(self.plan(), self.control)
        (self.old / "global" / "pg_control").write_bytes(b"started again")
        plan = self.plan()
        self.assertEqual(
            (plan["state"], plan["source"], plan["unfinished"]),
            ("upgrade", "18/docker", ["19/docker", STAGE]),
        )
        move.abandon_move(plan)
        self.assertEqual([p.name for p in self.root.iterdir()], ["18"])
        self.assertEqual(self.plan()["unfinished"], [])

    def test_two_clusters_in_use_stop_and_are_both_named(self) -> None:
        make_cluster(self.root, f"{STAGE}/new", "19")
        move.adopt_move(self.plan(), self.control)
        new = self.root / "19" / "docker"
        (new / "global" / "pg_control").write_bytes(b"served")
        move.abandon_move(self.plan())
        self.assertEqual(self.plan()["state"], "current")
        (self.old / "global" / "pg_control").write_bytes(b"started again")
        with self.assertRaisesRegex(
            cluster.VolumeError, f"{self.old} and {new} were both opened"
        ):
            self.plan()

    def test_the_moved_cluster_stays_current_without_the_old_one(self) -> None:
        make_cluster(self.root, f"{STAGE}/new", "19")
        move.adopt_move(self.plan(), self.control)
        shutil.rmtree(self.root / "18")
        self.assertEqual(self.plan()["state"], "current")

    def test_refuses_when_a_server_opened_the_old_cluster(self) -> None:
        make_cluster(self.root, f"{STAGE}/new", "19")
        (self.old / "global" / "pg_control").write_bytes(b"started again")
        with self.assertRaisesRegex(move.MoveError, "after it was copied"):
            move.adopt_move(self.plan(), self.control)
        self.assertEqual(self.plan()["state"], "upgrade")

    def test_refuses_a_cluster_that_is_not_the_new_major_or_not_complete(self) -> None:
        for version, broken in (("18", ""), ("19", "global/pg_control")):
            with self.subTest(version=version, broken=broken):
                move.open_move(self.plan())
                new = make_cluster(self.root, f"{STAGE}/new", version)
                if broken:
                    (new / broken).unlink()
                with self.assertRaisesRegex(move.MoveError, "holds no PostgreSQL 19"):
                    move.adopt_move(self.plan(), self.control)
                self.assertFalse((self.root / "19" / "docker").exists())


class TestAbandonMove(MoveCase):
    def test_removes_the_working_directories_and_nothing_else(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        before = self.snapshot()
        make_cluster(self.root, f"{STAGE}/old", "18")
        make_cluster(self.root, "20/docker.moving/old", "18")
        self.assertEqual(
            move.abandon_move(self.plan()), {"abandoned": [STAGE, "20/docker.moving"]}
        )
        self.assertEqual(differences(before, self.root), [])

    def test_a_directory_that_cannot_be_removed_is_named(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        move.open_move(self.plan())
        failed = mock.patch.object(
            move.shutil, "rmtree", side_effect=PermissionError("denied")
        )
        with failed, self.assertRaisesRegex(move.MoveError, f"{STAGE} is left.*denied"):
            move.abandon_move(self.plan())

    def test_removes_nothing_behind_a_link(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        foreign = self.base / "foreign"
        make_cluster(foreign, "docker.moving/old", "18")
        (self.root / "19").symlink_to(foreign)
        with self.assertRaisesRegex(move.MoveError, "19 is a link"):
            move.abandon_move(self.plan())
        self.assertTrue((foreign / "docker.moving/old/PG_VERSION").is_file())

    def test_a_link_the_server_puts_there_meanwhile_leads_nowhere(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        for major in ("17", "19"):
            (self.root / major / "docker.moving").mkdir(parents=True)
        foreign = make_cluster(self.base / "foreign", "docker.moving", "18")
        plan = self.plan()
        remove = shutil.rmtree

        def server(path: Path | str, **options: Any) -> None:
            remove(path, **options)
            if not (self.root / "19").is_symlink():
                (self.root / "19").rename(self.root / "aside")
                (self.root / "19").symlink_to(foreign.parent)

        with (
            mock.patch.object(move.shutil, "rmtree", side_effect=server),
            self.assertRaisesRegex(move.MoveError, "19 is a link"),
        ):
            move.abandon_move(plan)
        self.assertTrue((foreign / "PG_VERSION").is_file())

    def test_keeps_the_adopted_cluster(self) -> None:
        make_cluster(self.root, "19/docker", "19")
        (self.root / STAGE / "old").mkdir(parents=True)
        move.abandon_move(self.plan())
        plan = self.plan()
        self.assertEqual((plan["state"], plan["unfinished"]), ("current", []))


class TestMain(MoveCase):
    def _main(self, *argv: str, control: str = "") -> dict[str, Any]:
        out = io.StringIO()
        extra = ["--control", control] if control else []
        with contextlib.redirect_stdout(out):
            code = move.main([*argv, "--plan", json.dumps(self.plan()), *extra])
        self.assertEqual(code, 0)
        return json.loads(out.getvalue())

    def test_a_move_goes_from_open_to_adopt(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        self._main("open")
        self._main("check")
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(move.subprocess, "run", return_value=done):
            control = self._main("copy")["control"]
        make_cluster(self.root, f"{STAGE}/new", "19")
        self._main("adopt", control=control)
        self.assertEqual(self._main("abandon"), {"abandoned": [STAGE]})
        self.assertEqual(self.plan()["state"], "current")

    def test_a_refusal_exits_one_with_the_message(self) -> None:
        make_cluster(self.root, "18/docker", "18")
        self.free = 0
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = move.main(["open", "--plan", json.dumps(self.plan())])
        self.assertEqual(code, 1)
        self.assertIn("free room", err.getvalue())


if __name__ == "__main__":
    unittest.main()
