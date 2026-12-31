# covers: roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh roles/sys-svc-compose/files/shell/kubernetes/take_locks.sh utils/kubernetes/storage.py utils/kubernetes/steps.py
"""The step that gives an empty volume of a pod the files of its image."""

import fcntl
import filecmp
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.utils.unprivileged import unprivileged
from utils.cache.files import read_text
from utils.kubernetes.steps import step_program
from utils.kubernetes.storage import fill_volumes

SLOW_COPY = Path(__file__).parent / "fixtures" / "slow_copy.sh"


class TestFill(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.image, self.volume = self.root / "image", self.root / "volume"
        (self.image / "deep").mkdir(parents=True)
        (self.image / ".hidden").write_text("dot")
        (self.image / "deep" / "run.sh").write_text("new")
        (self.image / "deep" / "run.sh").chmod(0o750)
        self.volume.mkdir()
        self.programs = [os.environ["PATH"]]

    def fill(self, *pairs):
        return self.step(
            [
                "sh",
                "-c",
                step_program("fill_volumes.sh"),
                "sh",
                *map(str, pairs or (self.image, self.volume)),
            ]
        )

    def fill_shared(self, image, *beside):
        (step,) = fill_volumes(
            {
                "image": "app:1",
                "resources": {},
                "securityContext": {},
                "volumeMounts": [
                    {"name": "data", "mountPath": str(image), "readOnly": False},
                    *beside,
                ],
            },
            [{"name": "data", "persistentVolumeClaim": {"claimName": "data"}}],
            shared={"data"},
        )
        (mount,) = step["volumeMounts"]
        return self.step(
            [
                part.replace(mount["mountPath"], str(self.volume)).replace("$$(", "$(")
                for part in step["command"]
            ]
        )

    def step(self, command):
        folders = [str(self.root / "bin"), *self.programs]
        return subprocess.run(
            command,
            env={
                **os.environ,
                "PATH": os.pathsep.join(folders),
                "STARTED": str(self.root / "started"),
                "GO": str(self.root / "go"),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def held(self, folder=None):
        folder = folder or self.volume
        found = folder.rglob("*")  # nocheck: project-walk  folder of the test
        return sorted(str(f.relative_to(folder)) for f in found if f.is_file())

    def test_an_empty_volume_gets_the_files_of_the_image(self):
        for beside in ((), ("lost+found",)):
            with self.subTest(beside=beside):
                volume = self.root / f"volume-{len(beside)}"
                volume.mkdir()
                for name in beside:
                    (volume / name).mkdir()
                done = self.fill(self.image, volume)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.held(volume), [".hidden", "deep/run.sh"])
                self.assertTrue(os.access(volume / "deep" / "run.sh", os.X_OK))

    def test_a_pod_waits_for_the_copy_of_the_other_pod_of_its_volume(self):
        started, go = self.root / "started", self.root / "go"
        os.mkfifo(go)
        (self.root / "bin").mkdir()
        (self.root / "bin" / "cp").symlink_to(SLOW_COPY)
        other = self.root / "other"
        other.mkdir()
        (other / "of-the-other-image").write_text("late")
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.fill_shared, self.image)
            while not started.exists() and not first.done():
                time.sleep(0.01)
            self.assertTrue(started.exists(), "the first copy did not begin")
            second = pool.submit(self.fill_shared, other)
            with self.assertRaises(TimeoutError):
                second.result(timeout=0.5)
            go.write_text("\n")
            for done in (first.result(10), second.result(10)):
                self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual("once\n", read_text(str(started)))
        self.assertEqual(self.held(), [".hidden", "deep/run.sh"])

    def test_a_folder_another_mount_lies_in_is_made_while_the_volume_is_held(self):
        settings = self.image / "conf" / "deep" / "app.ini"
        below = {"name": "settings", "mountPath": str(settings), "readOnly": True}
        lock = os.open(self.volume, os.O_RDONLY)
        self.addCleanup(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(self.fill_shared, self.image, below)
            try:
                with self.assertRaises(TimeoutError):
                    waiting.result(timeout=0.5)
                self.assertEqual([], os.listdir(self.volume))
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
            done = waiting.result(10)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.held(), [".hidden", "deep/run.sh"])
        made = self.volume / "conf" / "deep"
        self.assertTrue(made.is_dir())
        self.assertEqual(os.geteuid(), made.stat().st_uid)

    def test_a_pod_whose_image_has_no_lock_says_so_and_copies_nothing(self):
        own = self.root / "programs-of-the-image"
        own.mkdir()
        (own / "sh").symlink_to(shutil.which("sh"))
        self.programs = [str(own)]
        done = self.fill_shared(self.image)
        self.assertNotEqual(0, done.returncode)
        for named in ("app:1", "flock", "data"):
            with self.subTest(named):
                self.assertIn(named, done.stderr)
        self.assertEqual([], self.held())

    def test_a_folder_the_step_makes_has_the_mode_of_the_image(self):
        for index, (mode, wanted) in enumerate(
            ((0o1777, 0o1777), (0o755, 0o755), (0o550, 0o750))
        ):
            with self.subTest(oct(mode)):
                self.image.chmod(mode)
                self.addCleanup(self.image.chmod, 0o755)
                made = self.volume / str(index) / "copy"
                made.parent.mkdir(mode=0o777)
                done = self.fill(self.image, made)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(oct(wanted), oct(made.stat().st_mode & 0o7777))
                self.assertEqual(self.held(made), [".hidden", "deep/run.sh"])

    def test_a_folder_behind_a_link_of_the_image_keeps_its_mode(self):
        self.image.chmod(0o1770)
        self.addCleanup(self.image.chmod, 0o755)
        link, made = self.root / "link", self.volume / "copy"
        link.symlink_to(self.image)
        done = self.fill(link, made)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(oct(0o1770), oct(made.stat().st_mode & 0o7777))
        self.assertEqual(self.held(made), [".hidden", "deep/run.sh"])

    def test_a_folder_the_image_does_not_hold_is_made_empty(self):
        made = self.volume / "copy"
        done = self.fill(self.root / "absent", made)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(oct(0o755), oct(made.stat().st_mode & 0o7777))
        self.assertEqual(self.held(made), [])

    def test_a_volume_keeps_its_own_mode(self):
        self.image.chmod(0o1777)
        self.volume.chmod(0o770)
        self.assertEqual(self.fill().returncode, 0)
        self.assertEqual(oct(0o770), oct(self.volume.stat().st_mode & 0o7777))

    def test_a_volume_in_use_is_left_alone(self):
        (self.volume / "own").write_text("kept")
        self.assertEqual(self.fill().returncode, 0)
        self.assertEqual(self.held(), ["own"])

    def test_a_mark_the_step_did_not_leave_starts_no_copy(self):
        (self.volume / "own").write_text("kept")
        mark = self.volume / ".infinito-filling"
        mark.mkdir()
        self.assertEqual(self.fill().returncode, 0)
        mark.rmdir()
        mark.symlink_to("/etc/passwd")
        self.assertEqual(self.fill().returncode, 0)
        self.assertNotIn(".hidden", self.held())

    def test_a_volume_that_cannot_be_listed_is_not_touched(self):
        (self.root / "bin").mkdir()
        broken = self.root / "bin" / "ls"
        broken.write_text("#!/bin/sh\nexit 2\n")
        broken.chmod(0o755)
        self.assertNotEqual(self.fill().returncode, 0)
        self.assertEqual(self.held(), [])

    def test_a_file_the_app_deleted_stays_deleted(self):
        self.fill()
        (self.volume / ".hidden").unlink()
        self.fill()
        self.assertEqual(self.held(), ["deep/run.sh"])

    def test_a_copy_that_broke_off_is_finished(self):
        (self.root / "bin").mkdir()
        broken = self.root / "bin" / "cp"
        broken.write_text(
            '#!/bin/sh\n: >"$3/.hidden"\nchmod 444 "$3/.hidden"\nexit 1\n'
        )
        broken.chmod(0o755)
        self.assertNotEqual(self.fill().returncode, 0)
        broken.unlink()
        self.assertEqual(self.fill().returncode, 0)
        kept = (self.volume / ".hidden").read_text()  # nocheck: cache-read  own file
        self.assertEqual(kept, "dot")
        self.assertEqual(self.held(), [".hidden", "deep/run.sh"])

    @unprivileged
    def test_a_file_the_image_locks_can_be_written_by_the_user_of_the_pod(self):
        outside = self.root / "outside"
        outside.write_text("not of the image")
        outside.chmod(0o440)
        (self.image / "link").symlink_to(outside)
        (self.image / ".hidden").chmod(0o440)
        (self.image / "deep" / "run.sh").chmod(0o550)
        (self.image / "deep").chmod(0o550)
        self.addCleanup((self.image / "deep").chmod, 0o750)
        done = self.fill()
        self.assertEqual(done.returncode, 0, done.stderr)
        for path in (".hidden", "deep/run.sh"):
            with self.subTest(path):
                (self.volume / path).write_text("changed")
        (self.volume / "deep" / "added").write_text("beside")
        self.assertTrue(os.access(self.volume / "deep" / "run.sh", os.X_OK))
        self.assertFalse(os.access(self.volume / ".hidden", os.X_OK))
        self.assertEqual(0o440, outside.stat().st_mode & 0o777)

    @unprivileged
    def test_a_copy_that_broke_off_behind_a_locked_folder_is_finished(self):
        (self.image / "deep").chmod(0o550)
        self.addCleanup((self.image / "deep").chmod, 0o750)
        (self.volume / ".infinito-filling").touch()
        (self.volume / "deep").mkdir()
        (self.volume / "deep" / "run.sh").write_text("ne")
        (self.volume / "deep" / "run.sh").chmod(0o440)
        (self.volume / "deep").chmod(0o550)
        done = self.fill()
        self.assertEqual(done.returncode, 0, done.stderr)
        copied, wanted = (
            home / "deep" / "run.sh" for home in (self.volume, self.image)
        )
        self.assertTrue(filecmp.cmp(copied, wanted, shallow=False))

    def test_a_path_the_image_does_not_hold_leaves_the_volume_empty(self):
        second = self.root / "second"
        second.mkdir()
        done = self.fill(self.root / "absent", self.volume, self.image, second)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.held(), [])
        self.assertEqual(self.held(second), [".hidden", "deep/run.sh"])

    def test_the_folders_another_mount_lies_in_are_made_beside_the_files(self):
        wanted = [self.volume / "deep" / "inside", self.volume / "conf"]
        for state in ("empty", "in use"):
            with self.subTest(state):
                done = self.fill(self.image, self.volume, "--", *wanted)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.held(), [".hidden", "deep/run.sh"])
                self.assertTrue(all(folder.is_dir() for folder in wanted))
                wanted[1].rmdir()


if __name__ == "__main__":
    unittest.main()
