"""The clean-up keeps the newest finished version and every version somebody still reads."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ._full_disk import clean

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

    def test_the_newest_finished_version_stays_beside_the_last_one(self) -> None:
        for name in MARKS:
            with self.subTest(mark=name):
                self.setUp()
                self.mark(VERSIONS[1], name)
                self.mark(VERSIONS[3], name)
                self.assertEqual(
                    clean(self.application, MARKS), [VERSIONS[3], VERSIONS[5]]
                )

    def test_a_finished_last_version_is_enough(self) -> None:
        self.mark(VERSIONS[2], MARKS[0])
        self.mark(VERSIONS[5], MARKS[0])
        self.assertEqual(clean(self.application, MARKS), [VERSIONS[5]])

    def test_without_any_mark_the_last_version_stays(self) -> None:
        self.assertEqual(clean(self.application, MARKS), [VERSIONS[5]])

    def test_a_version_with_an_open_file_deep_inside_stays(self) -> None:
        read = self.application / VERSIONS[2] / "files" / "volume" / "data"
        with read.open() as handle:
            reader = subprocess.Popen(["sleep", "60"], stdin=handle)
        self.addCleanup(reader.wait)
        self.addCleanup(reader.kill)
        self.assertEqual(clean(self.application, MARKS), [VERSIONS[2], VERSIONS[5]])


if __name__ == "__main__":
    unittest.main()
