"""The clean-up keeps the newest finished version and every version somebody still reads."""

from __future__ import annotations

import io
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-cln-bkps/files/python/script.py"
MARKS = ["own-mark", "manifest.json"]
VERSIONS = [f"2026010{day}000000" for day in range(1, 7)]


@unittest.skipUnless(shutil.which("lsof"), "the clean-up asks the real lsof")
class TestTheKeptVersions(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.application = self.root / "host" / "application"
        for version in VERSIONS:
            deep = self.application / version / "files" / "volume"
            deep.mkdir(parents=True)
            (deep / "data").write_text("payload")

    def mark(self, version: str, name: str) -> None:
        (self.application / version / name).write_text("")

    def clean(self) -> list[str]:
        """
        Returns:
            The versions a clean-up of a full disk leaves.
        """
        full = ModuleType("psutil")
        full.disk_usage = lambda _: SimpleNamespace(percent=90)
        argv = ["script.py", "--maximum-backup-size-percent", "75"]
        argv += ["--backups-folder-path", str(self.root)]
        argv += ["--finished-marks", *MARKS]
        with (
            patch.dict(sys.modules, {"psutil": full}),
            patch.object(sys, "argv", argv),
            redirect_stdout(io.StringIO()),
        ):
            runpy.run_path(str(SCRIPT), run_name="__main__")
        return sorted(path.name for path in self.application.iterdir())

    def test_the_newest_finished_version_stays_beside_the_last_one(self) -> None:
        for name in MARKS:
            with self.subTest(mark=name):
                self.setUp()
                self.mark(VERSIONS[1], name)
                self.mark(VERSIONS[3], name)
                self.assertEqual(self.clean(), [VERSIONS[3], VERSIONS[5]])

    def test_a_finished_last_version_is_enough(self) -> None:
        self.mark(VERSIONS[2], MARKS[0])
        self.mark(VERSIONS[5], MARKS[0])
        self.assertEqual(self.clean(), [VERSIONS[5]])

    def test_without_any_mark_the_last_version_stays(self) -> None:
        self.assertEqual(self.clean(), [VERSIONS[5]])

    def test_a_version_with_an_open_file_deep_inside_stays(self) -> None:
        read = self.application / VERSIONS[2] / "files" / "volume" / "data"
        with read.open() as handle:
            reader = subprocess.Popen(["sleep", "60"], stdin=handle)
        self.addCleanup(reader.wait)
        self.addCleanup(reader.kill)
        self.assertEqual(self.clean(), [VERSIONS[2], VERSIONS[5]])


if __name__ == "__main__":
    unittest.main()
