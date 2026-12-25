import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-matrix/files/flavor/ansible/reconfigure.sh"
CONTAINER_STUB = Path(__file__).parent / "fixtures" / "container.sh"


class TestReconfigure(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "container").symlink_to(CONTAINER_STUB)
        self.log = self.root / "calls.log"
        self.log.touch()
        self.volume = self.root / "volumes" / "matrix_mdad_state"
        self.marker = self.volume / "bootstrap.done"

    def reconfigure(self, running):
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                **os.environ,
                "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
                "MATRIX_MDAD_VOLUME": self.volume.name,
                "MATRIX_MDAD_CONTAINER": "matrix-mdad",
                "STUB_VOLUMES": str(self.volume.parent),
                "STUB_RUNNING": running,
                "STUB_MARKER": str(self.marker),
                "STUB_LOG": str(self.log),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_the_runner_restarts_without_the_marker_so_that_it_plays_again(self):
        self.volume.mkdir(parents=True)
        self.marker.touch()
        neighbour = self.volume / "inventory"
        neighbour.touch()
        self.assertEqual(
            self.reconfigure("matrix-mdad"), ["restart matrix-mdad, marker gone"]
        )
        self.assertTrue(neighbour.exists())

    def test_a_first_deploy_has_neither_volume_nor_runner_and_passes(self):
        self.assertEqual(self.reconfigure("matrix-mdad-db"), [])
        self.assertFalse(self.volume.exists())


if __name__ == "__main__":
    unittest.main()
