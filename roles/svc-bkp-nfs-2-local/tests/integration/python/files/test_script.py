"""Run roles/svc-bkp-nfs-2-local/files/shell/script.sh against real tempdirs and
verify the differential snapshot semantics: a missing source SKIPs without
side effects, unchanged files are hard-linked between generations instead of
copied, changed files get their own inode, and deletions do not reach back
into older generations."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.utils.rsync import STANDIN, standin_rsync
from tests.utils.unprivileged import unprivileged

from . import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles" / "svc-bkp-nfs-2-local" / "files" / "shell" / "script.sh"
)
RECOVER = (
    PROJECT_ROOT / "roles" / "svc-bkp-nfs-2-local" / "files" / "python" / "recover.py"
)
REPO_NAME = "backup-nfs-to-local"
MARK = "mark-of-the-test"
WATCHED_RSYNC = Path(__file__).parent / "fixtures" / "watched_rsync.sh"


class NfsBackupScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.source = base / "export"
        self.backups = base / "backups"
        self.source.mkdir()
        self.backups.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, source=None, generation=None, excludes=(), rsync=None):
        env = {**os.environ, **(rsync or {})}
        if generation is not None:
            env["BKP_NFS_2_LOCAL_GENERATION"] = generation
        cmd = [
            "bash",
            str(SCRIPT),
            str(source or self.source),
            str(self.backups),
            REPO_NAME,
            MARK,
            *excludes,
        ]
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    def _generations(self):
        machine_dirs = list(self.backups.iterdir())
        self.assertEqual(len(machine_dirs), 1)
        repo_dir = machine_dirs[0] / REPO_NAME
        return sorted(repo_dir.iterdir())

    def test_missing_source_fails_loudly_without_side_effects(self):
        result = self._run(source=Path(self.tmp.name) / "does-not-exist")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR", result.stderr)
        self.assertEqual(list(self.backups.iterdir()), [])

    def test_first_run_creates_full_snapshot(self):
        (self.source / "a.txt").write_text("hello")
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        generations = self._generations()
        self.assertEqual(len(generations), 1)
        content = (
            generations[0] / "files" / "a.txt"
        ).read_text()  # nocheck: cache-read tempdir fixture
        self.assertEqual(content, "hello")

    def test_snapshot_keeps_user_xattrs(self):
        (self.source / "a.txt").write_text("hello")
        os.setxattr(self.source / "a.txt", "user.oc.id", b"space-1")
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        snapshot = self._generations()[0] / "files" / "a.txt"
        self.assertEqual(os.getxattr(snapshot, "user.oc.id"), b"space-1")

    def test_second_run_hardlinks_unchanged_files(self):
        (self.source / "a.txt").write_text("hello")
        self.assertEqual(self._run(generation="20240101000000").returncode, 0)
        self.assertEqual(self._run(generation="20240101000001").returncode, 0)

        generations = self._generations()
        self.assertEqual(len(generations), 2)
        first = generations[0] / "files" / "a.txt"
        second = generations[1] / "files" / "a.txt"
        self.assertEqual(first.stat().st_ino, second.stat().st_ino)
        self.assertEqual(second.stat().st_nlink, 2)

    def test_changed_file_gets_own_inode_and_history_survives(self):
        changed = self.source / "a.txt"
        changed.write_text("v1")
        os.utime(changed, (1000000000, 1000000000))
        self.assertEqual(self._run(generation="20240101000000").returncode, 0)
        changed.write_text("v2")
        self.assertEqual(self._run(generation="20240101000001").returncode, 0)

        generations = self._generations()
        first = generations[0] / "files" / "a.txt"
        second = generations[1] / "files" / "a.txt"
        self.assertNotEqual(first.stat().st_ino, second.stat().st_ino)
        first_content = first.read_text()  # nocheck: cache-read tempdir fixture
        second_content = second.read_text()  # nocheck: cache-read tempdir fixture
        self.assertEqual(first_content, "v1")
        self.assertEqual(second_content, "v2")

    @unprivileged
    def test_failed_rsync_removes_incomplete_generation(self):
        secret = self.source / "unreadable.txt"
        secret.write_text("nope")
        secret.chmod(0o000)
        result = self._run()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("incomplete generation removed", result.stderr)
        machine_dirs = list(self.backups.iterdir())
        if machine_dirs:
            self.assertEqual(list((machine_dirs[0] / REPO_NAME).iterdir()), [])

    def test_exclude_is_anchored_and_survives_link_dest(self):
        shared = self.source / "infinito-state" / "backup" / "hash" / "repo"
        shared.mkdir(parents=True)
        (shared / "dump.sql").write_text("secret")
        decoy = self.source / "app" / "infinito-state" / "backup"
        decoy.mkdir(parents=True)
        (decoy / "decoy.txt").write_text("decoy")
        (self.source / "infinito-state" / "state.txt").write_text("state")

        excludes = ["infinito-state/backup"]
        self.assertEqual(
            self._run(generation="20240101000000", excludes=excludes).returncode, 0
        )
        self.assertEqual(
            self._run(generation="20240101000001", excludes=excludes).returncode, 0
        )

        for generation in self._generations():
            files = generation / "files"
            self.assertFalse((files / "infinito-state" / "backup").exists())
            self.assertTrue((files / "infinito-state" / "state.txt").is_file())
            self.assertTrue(
                (files / "app" / "infinito-state" / "backup" / "decoy.txt").is_file()
            )

    def test_every_excluded_volume_dir_stays_out_of_the_snapshot(self):
        state = self.source / "infinito-state"
        for name in ("backup", "docs_sites", "nextcloud_whiteboard_tmp"):
            (state / name).mkdir(parents=True)
            (state / name / "blob").write_text(name)
        (state / "nextcloud_data").mkdir()
        (state / "nextcloud_data" / "user.txt").write_text("user")

        result = self._run(
            excludes=[
                "infinito-state/backup",
                "infinito-state/docs_sites",
                "infinito-state/nextcloud_whiteboard_tmp",
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        files = self._generations()[0] / "files" / "infinito-state"
        self.assertEqual(sorted(p.name for p in files.iterdir()), ["nextcloud_data"])
        self.assertTrue((files / "nextcloud_data" / "user.txt").is_file())

    def test_restoring_a_generation_spares_excluded_volumes_and_the_backup_root(self):
        state = self.source / "infinito-state"
        self.backups = state / "backup"
        self.backups.mkdir(parents=True)
        db_file = state / "app_data" / "db"
        site_file = state / "docs_sites" / "site"
        db_file.parent.mkdir()
        site_file.parent.mkdir()
        db_file.write_text("v1")
        site_file.write_text("regenerable")
        excludes = ["infinito-state/backup", "infinito-state/docs_sites"]
        for generation in ("20240101000000", "20240101000001"):
            result = self._run(generation=generation, excludes=excludes)
            self.assertEqual(result.returncode, 0, result.stderr)
        first, second = (g / "files" / "infinito-state" for g in self._generations())
        self.assertEqual(sorted(p.name for p in second.iterdir()), ["app_data"])
        self.assertEqual(
            (first / "app_data" / "db").stat().st_ino,
            (second / "app_data" / "db").stat().st_ino,
        )

        db_file.write_text("corrupted")
        (state / "app_data" / "stale").write_text("stale")
        site_file.write_text("rebuilt")
        result = subprocess.run(
            [
                sys.executable,
                str(RECOVER),
                str(second.parent),
                str(self.source),
                "--no-safety-backup",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        db = db_file.read_text()  # nocheck: cache-read tempdir fixture
        site = site_file.read_text()  # nocheck: cache-read tempdir fixture
        self.assertEqual(db, "v1")
        self.assertEqual(site, "rebuilt")
        self.assertFalse((state / "app_data" / "stale").exists())
        self.assertTrue((first / "app_data" / "db").is_file())
        self.assertTrue((second / "app_data" / "db").is_file())

    def test_deleted_file_vanishes_only_from_new_generation(self):
        (self.source / "keep.txt").write_text("keep")
        (self.source / "gone.txt").write_text("gone")
        self.assertEqual(self._run(generation="20240101000000").returncode, 0)
        (self.source / "gone.txt").unlink()
        self.assertEqual(self._run(generation="20240101000001").returncode, 0)

        generations = self._generations()
        self.assertTrue((generations[0] / "files" / "gone.txt").is_file())
        self.assertFalse((generations[1] / "files" / "gone.txt").exists())
        self.assertTrue((generations[1] / "files" / "keep.txt").is_file())

    def _standin(self, *ends):
        folder = Path(self.tmp.name) / f"standin-{'-'.join(map(str, ends))}"
        folder.mkdir()
        return standin_rsync(folder, ends)

    def test_a_finished_generation_carries_the_mark_beside_the_files(self):
        (self.source / "a.txt").write_text("hello")
        for end in (0, 24):
            with self.subTest(rsync=end):
                name = f"202401010000{end:02}"
                result = self._run(generation=name, rsync=self._standin(end))
                self.assertEqual(result.returncode, 0, result.stderr)
                newest = self._generations()[-1]
                self.assertEqual(newest.name, name)
                self.assertEqual(
                    sorted(entry.name for entry in newest.iterdir()), ["files", MARK]
                )

    def test_a_generation_written_again_loses_its_mark_before_the_copy(self):
        (self.source / "a.txt").write_text("hello")
        name = "20240101000000"
        self.assertEqual(
            self._run(generation=name, rsync=self._standin(0)).returncode, 0
        )
        env = self._standin()
        watch = Path(self.tmp.name) / "watch-bin"
        watch.mkdir()
        (watch / "rsync").symlink_to(WATCHED_RSYNC)
        seen = Path(self.tmp.name) / "seen"
        env = {
            **env,
            "PATH": f"{watch}{os.pathsep}{env['PATH']}",
            "WATCHED_ANSWER": str(seen),
            "WATCHED_MARK": str(self._generations()[0] / MARK),
            "WATCHED_RSYNC": str(STANDIN),
        }
        result = self._run(generation=name, rsync=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.read_text(), "absent\n")  # nocheck: cache-read
        self.assertTrue((self._generations()[0] / MARK).is_file())


if __name__ == "__main__":
    unittest.main()
