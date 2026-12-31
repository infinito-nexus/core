from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-presenton/files/shell/garbage_collector.sh"
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
ROUTINE = 60
PRESSURE = 10


class TestGarbageCollector(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        (self.base / "container").symlink_to(FAKE_CONTAINER)
        self.exports = self.base / "exports"

    def _export(self, name: str, age_minutes: int) -> Path:
        path = self.exports / "users" / "one" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        stamp = time.time() - age_minutes * 60
        os.utime(path, (stamp, stamp))
        return path

    def _run(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(SCRIPT), *arguments],
            env={
                "PATH": f"{self.base}{os.pathsep}{os.environ['PATH']}",
                "GARBAGE_COLLECTOR_ADDRESS": "presenton",
                "GARBAGE_COLLECTOR_APP_TIMEOUT": "30",
                "PRESENTON_GARBAGE_COLLECTOR_DIRECTORY": str(self.exports),
                "PRESENTON_GARBAGE_COLLECTOR_MINUTES_ROUTINE": str(ROUTINE),
                "PRESENTON_GARBAGE_COLLECTOR_MINUTES_PRESSURE": str(PRESSURE),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_fresh_instance_has_nothing_to_clean(self) -> None:
        self.assertEqual(self._run("routine").returncode, 0)

    def test_each_mode_removes_only_exports_older_than_its_age(self) -> None:
        for mode, minutes in (("routine", ROUTINE), ("pressure", PRESSURE)):
            with self.subTest(mode=mode):
                old = self._export("old.pptx", minutes + 5)
                young = self._export("young.pptx", minutes - 5)
                result = self._run(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(old.exists())
                self.assertTrue(young.exists())

    def test_anything_but_one_known_mode_touches_nothing(self) -> None:
        old = self._export("old.pptx", ROUTINE + 5)
        for arguments in ((), ("purge",), ("routine", "now")):
            with self.subTest(arguments=arguments):
                self.assertEqual(self._run(*arguments).returncode, 64)
                self.assertTrue(old.exists())


if __name__ == "__main__":
    unittest.main()
