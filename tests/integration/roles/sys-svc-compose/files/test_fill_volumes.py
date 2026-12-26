# covers: roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh
"""The step that gives an empty volume of a pod the files of its image."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.kubernetes.steps import step_program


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

    def fill(self, *pairs):
        return subprocess.run(
            [
                "sh",
                "-c",
                step_program("fill_volumes.sh"),
                "sh",
                *map(str, pairs or (self.image, self.volume)),
            ],
            env={**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"},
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

    def test_a_path_the_image_does_not_hold_leaves_the_volume_empty(self):
        second = self.root / "second"
        second.mkdir()
        done = self.fill(self.root / "absent", self.volume, self.image, second)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.held(), [])
        self.assertEqual(self.held(second), [".hidden", "deep/run.sh"])


if __name__ == "__main__":
    unittest.main()
