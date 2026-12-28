from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-espocrm/files/shell/drop_cache.sh"
RM = Path(__file__).parent / "fixtures" / "rm.sh"
METADATA = "application/metadata.php"


class TestDropCache(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.cache = self.data / "cache"
        (self.data / "config.php").touch()

    def _fill(self, folder: str) -> None:
        file = self.data / folder / METADATA
        file.parent.mkdir(parents=True)
        file.touch()

    def _drop(self) -> set[str]:
        completed = subprocess.run(
            ["sh", str(SCRIPT), str(self.cache)],
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return {entry.name for entry in self.data.iterdir()}

    def test_the_cache_goes_and_the_other_data_stays(self) -> None:
        self._fill("cache")
        self.assertEqual(self._drop(), {"config.php"})

    def test_data_without_a_cache_passes(self) -> None:
        self.assertEqual(self._drop(), {"config.php"})

    def test_the_leftover_of_an_interrupted_run_goes_as_well(self) -> None:
        self._fill("cache")
        self._fill("cache.stale")
        self.assertEqual(self._drop(), {"config.php"})

    def test_a_link_put_in_the_way_takes_the_cache_nowhere(self) -> None:
        self._fill("cache")
        elsewhere = self.data / "elsewhere"
        elsewhere.mkdir()
        programs = self.data / "bin"
        programs.mkdir()
        (programs / "rm").symlink_to(RM)
        completed = subprocess.run(
            ["sh", str(SCRIPT), str(self.cache)],
            capture_output=True,
            check=False,
            env={
                "ELSEWHERE": str(elsewhere),
                "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
            },
            text=True,
            timeout=30,
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertTrue((self.cache / METADATA).is_file())


if __name__ == "__main__":
    unittest.main()
