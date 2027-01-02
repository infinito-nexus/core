from __future__ import annotations

import hashlib
import importlib
import io
import runpy
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

from ._fake_bao import install, read_state, run

_unit = importlib.import_module(
    "roles.web-app-openbao.tests.unit.python.test_workspace_transit"
)
WORKSPACE = _unit.WORKSPACE
apply_tasks = _unit.apply_tasks
block_task = _unit.block_task
environment = _unit.environment

APPLICATION_ID = "web-app-openbao"
MARK = "mark-of-the-test"
ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"


def app_dir(scratch: Path) -> Path:
    machine = hashlib.sha256(b"0123456789abcdef\n").hexdigest()
    return scratch / "backups" / machine / APPLICATION_ID


def snapshot_files(scratch: Path) -> list[Path]:
    """
    Args:
        scratch: the directory whose ``backups`` folder is searched.

    Returns:
        Every snapshot file up to four levels below the backups root, so a
        hashed and an unhashed tree are both seen.
    """
    backups = scratch / "backups"
    return [
        path
        for depth in range(1, 5)
        for path in backups.glob("/".join(["*"] * (depth - 1) + ["ws-*.snap*"]))
    ]


def versions(scratch: Path) -> list[Path]:
    return sorted(app_dir(scratch).iterdir())


def snapshot(
    scratch: Path,
    mode: str,
    keep: int,
    older: list[str],
    machine_id: bool = True,
) -> tuple[dict[str, Any], bool]:
    """
    Args:
        scratch: the directory the fakes and the backups root live in.
        machine_id: whether the machine-id file exists.
        mode: what the fake ``bao operator raft snapshot save`` does: ``ok``,
            ``fail`` or ``empty``.
        keep: the ``OPENBAO_RAFT_SNAPSHOT_KEEP`` the task renders with.
        older: names of snapshot version directories already present, oldest first.

    Returns:
        What the snapshot task registers, and whether its ``failed_when`` holds.
    """
    task = block_task("openbao_workspace_snapshot")
    if machine_id:
        (scratch / "machine-id").write_text("0123456789abcdef\n", encoding="utf-8")
    command = (
        environment()
        .from_string(task["ansible.builtin.shell"])
        .render(
            OPENBAO_RAFT_SNAPSHOT_ROOT=str(scratch / "backups"),
            OPENBAO_MACHINE_ID_FILE=str(scratch / "machine-id"),
            OPENBAO_RAFT_SNAPSHOT_KEEP=str(keep),
            OPENBAO_RAFT_SNAPSHOT_MARK=MARK,
            OPENBAO_LOCAL_CID="openbao-cid",
            WORKSPACE=WORKSPACE,
            application_id=APPLICATION_ID,
        )
    )
    app = app_dir(scratch)
    app.mkdir(parents=True, exist_ok=True)
    for name in older:
        (app / name).mkdir()
        (app / name / "ws-other.snap").write_bytes(b"older-snapshot")
    script = (
        ROLE_DIR / "files/shell/write-raft-snapshot.sh"
    ).read_text(  # nocheck: cache-read test fixture
        encoding="utf-8"
    )
    env = {**install(scratch), "FAKE_BAO_SNAPSHOT": mode}
    completed = run(["sh", "-c", command], env, stdin=script)
    result = {"rc": completed.returncode, "stdout": completed.stdout}
    failed = environment().compile_expression(task["failed_when"])(
        openbao_workspace_snapshot=result
    )
    return result, bool(failed)


def run_cleanup(root: Path) -> str:
    """
    Args:
        root: the scratch directory whose ``backups`` folder the cleanup walks.

    Returns:
        What ``sys-ctl-cln-bkps`` prints over a full disk without open files, with another host's versions beside.
    """
    script = PROJECT_ROOT / "roles/sys-ctl-cln-bkps/files/python/script.py"
    fake_psutil = ModuleType("psutil")
    fake_psutil.disk_usage = lambda _: SimpleNamespace(percent=90)
    other = root / "backups" / "other-host" / "web-app-other"
    for name in ("20260101000000", "20260102000000", "20260103000000"):
        (other / name).mkdir(parents=True, exist_ok=True)
    argv = [
        "script.py",
        "--maximum-backup-size-percent",
        "75",
        "--backups-folder-path",
        str(root / "backups"),
        "--finished-marks",
        MARK,
    ]
    with (
        patch.dict(sys.modules, {"psutil": fake_psutil}),
        patch.object(sys, "argv", argv),
        patch("time.time", return_value=0),
        patch("subprocess.run", return_value=SimpleNamespace(returncode=1, stdout=b"")),
        redirect_stdout(io.StringIO()) as out,
    ):
        runpy.run_path(str(script), run_name="__main__")
    return out.getvalue()


class TestTheSnapshotFollowsTheKey(unittest.TestCase):
    def test_apply_fails_without_a_snapshot(self) -> None:
        for mode in ("fail", "empty"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as scratch:
                _, failed = snapshot(Path(scratch), mode, 3, [])
                self.assertTrue(failed)
                self.assertEqual(versions(Path(scratch)), [])

    def test_a_written_snapshot_lands_in_a_version_directory(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            result, failed = snapshot(Path(scratch), "ok", 3, [])
            self.assertFalse(failed, result)
            (version,) = versions(Path(scratch))
            self.assertRegex(version.name, r"^\d{14}-\d+$")
            self.assertTrue(version.is_dir())
            written = version / f"ws-{WORKSPACE}.snap"
            self.assertEqual(set(version.iterdir()), {written, version / MARK})
            self.assertEqual(
                written.read_bytes(),  # nocheck: cache-read tempdir
                b"raft-snapshot-bytes",
            )
            self.assertEqual(written.stat().st_mode & 0o077, 0)

    def test_only_the_newest_snapshots_stay(self) -> None:
        older = [f"2026010{day}000000" for day in range(1, 5)]
        with tempfile.TemporaryDirectory() as scratch:
            result, failed = snapshot(Path(scratch), "ok", 2, older)
            self.assertFalse(failed, result)
            kept = [path.name for path in versions(Path(scratch))]
            self.assertEqual(len(kept), 2)
            self.assertIn(older[-1], kept)

    def test_fewer_snapshots_than_kept_are_all_left(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            result, failed = snapshot(Path(scratch), "ok", 3, ["20260101000000"])
            self.assertFalse(failed, result)
            self.assertEqual(len(versions(Path(scratch))), 2)

    def test_the_backup_cleanup_walks_the_snapshot_tree(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            result, failed = snapshot(root, "ok", 3, ["20260102000000"])
            self.assertFalse(failed, result)
            self.assertIn("Cleaning up finished.", run_cleanup(root))

    def test_a_missing_machine_id_writes_no_snapshot_anywhere(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            result, failed = snapshot(root, "ok", 3, [], machine_id=False)
            self.assertTrue(failed, result)
            self.assertEqual(snapshot_files(root), [])

    def test_the_migration_path_never_holds_a_written_snapshot(self) -> None:
        task = next(
            task
            for task in apply_tasks()
            if "block" not in task
            and "OPENBAO_RAFT_SNAPSHOT_ROOT"
            in str(task.get("ansible.builtin.file", {}).get("path"))
        )
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            result, failed = snapshot(root, "ok", 3, [])
            self.assertFalse(failed, result)
            (written,) = snapshot_files(root)
            dropped = Path(
                environment()
                .from_string(task["ansible.builtin.file"]["path"])
                .render(
                    OPENBAO_RAFT_SNAPSHOT_ROOT=str(root / "backups"),
                    application_id=APPLICATION_ID,
                )
            )
            self.assertNotEqual(dropped, written)
            self.assertNotIn(dropped, written.parents)


class TestTheTransitKey(unittest.TestCase):
    def test_apply_creates_a_non_exportable_key_once(self) -> None:
        task = next(
            task
            for task in apply_tasks()
            if task.get("register") == "openbao_workspace_key"
        )
        command = (
            environment()
            .from_string(task["ansible.builtin.shell"])
            .render(
                OPENBAO_LOCAL_CID="openbao-cid",
                OPENBAO_TRANSIT_MOUNT="transit",
                WORKSPACE=WORKSPACE,
            )
        )
        key = f"transit/keys/ws-{WORKSPACE}-provision"
        with tempfile.TemporaryDirectory() as scratch:
            completed = run(["sh", "-c", command], install(Path(scratch)))
            state = read_state(Path(scratch))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.split(), ["OPENBAO_CHANGED"])
        self.assertEqual(state["writes"], [key])
        self.assertEqual(
            {
                field: state["config"][key][field]
                for field in ("type", "exportable", "allow_plaintext_backup")
            },
            {
                "type": "aes256-gcm96",
                "exportable": "false",
                "allow_plaintext_backup": "false",
            },
        )
        statements = [part.strip() for part in shlex.split(command)[-1].split(";")]
        self.assertEqual(statements[1], "bao read $k >/dev/null 2>&1 && exit 0")


if __name__ == "__main__":
    unittest.main()
