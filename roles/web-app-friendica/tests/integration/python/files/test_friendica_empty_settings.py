# covers: roles/web-app-friendica/files/shell/friendica-init-gate.sh roles/web-app-friendica/tests/integration/python/fixtures/local.config.php
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

GATE = PROJECT_ROOT / "roles/web-app-friendica/files/shell/friendica-init-gate.sh"
SETTINGS = (
    PROJECT_ROOT
    / "roles/web-app-friendica/tests/integration/python/fixtures/local.config.php"
)


class TestEmptySettings(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.config = Path(scratch.name) / "config"
        self.tools = Path(scratch.name) / "tools"
        self.tools.mkdir()
        (self.tools / "sleep").symlink_to("/bin/false")

    def _start(self, slot: str) -> str:
        """
        Args:
            slot: the number of the replica on Swarm.

        Returns:
            What the script said until it handed over to the image or had to wait.
        """
        done = subprocess.run(
            ["sh", str(GATE), "true"],
            env={
                "PATH": f"{self.tools}{os.pathsep}{os.environ['PATH']}",
                "FRIENDICA_CONFIG_FILE": str(self.config / "local.config.php"),
                "TASK_SLOT": slot,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return done.stderr

    def test_a_file_that_a_mount_left_empty_does_not_stop_friendica(self) -> None:
        self.config.mkdir()
        (self.config / "ldapauth.config.php").touch()
        (self.config / "zz-infinito-design.config.php").touch()
        shutil.copyfile(SETTINGS, self.config / "local.config.php")
        self._start("1")
        self.assertEqual(
            ["local.config.php"], [path.name for path in self.config.iterdir()]
        )

    def test_an_empty_file_that_no_mount_left_stays(self) -> None:
        self.config.mkdir()
        names = ["local.config.php", "node.config.php", "notes.txt"]
        for name in names:
            (self.config / name).touch()
        self._start("1")
        self.assertEqual(names, sorted(path.name for path in self.config.iterdir()))

    def test_a_mounted_file_with_settings_stays(self) -> None:
        self.config.mkdir()
        mounted = self.config / "ldapauth.config.php"
        shutil.copyfile(SETTINGS, mounted)
        self._start("1")
        self.assertTrue(mounted.exists())

    def test_a_second_replica_leaves_the_file_the_first_one_begins(self) -> None:
        self.config.mkdir()
        begun = self.config / "local.config.php"
        begun.touch()
        self._start("2")
        self.assertTrue(begun.exists())

    def test_a_volume_without_settings_reaches_the_entrypoint_of_the_image(
        self,
    ) -> None:
        self.assertIn("/entrypoint.sh", self._start("1"))


if __name__ == "__main__":
    unittest.main()
