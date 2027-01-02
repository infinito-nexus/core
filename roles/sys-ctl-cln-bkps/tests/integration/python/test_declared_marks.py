# covers: roles/sys-ctl-cln-bkps/meta/services.yml roles/sys-ctl-cln-bkps/files/python/script.py pyproject.toml
"""The declared marks name the versions the backup program itself calls complete."""

from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from baudolo.backup.app import finish_generation
from baudolo.backup.dumps import VolumeOutcome

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT
from ._full_disk import clean

ROLE = PROJECT_ROOT / "roles/sys-ctl-cln-bkps"
FIRST, SECOND, THIRD, LAST = (f"2026010{day}000000" for day in range(1, 5))


@unittest.skipUnless(shutil.which("lsof"), "the clean-up asks the real lsof")
class TestTheDeclaredMarks(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.application = self.root / "host" / "application"
        (self.application / LAST).mkdir(parents=True)
        services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        self.marks = services["bkps"]["finished_marks"].values()

    def backed_up(self, version: str, volumes: list[str], failed: list[str]) -> None:
        """
        Args:
            version: the version the backup program ends.
            volumes: the volumes it captured.
            failed: the volumes whose backup failed.
        """
        folder = self.application / version
        folder.mkdir()
        (folder / "data").write_text("payload")
        outcomes = {
            volume: VolumeOutcome(database=False, dumped=False) for volume in volumes
        }
        with redirect_stderr(io.StringIO()):
            self.assertTrue(finish_generation(str(folder), outcomes, failed))

    def test_the_last_complete_version_outlives_failed_and_empty_ones(self) -> None:
        self.backed_up(FIRST, ["files"], [])
        self.backed_up(SECOND, ["files"], ["database"])
        self.backed_up(THIRD, [], [])
        self.assertEqual(clean(self.application, self.marks), [FIRST, LAST])

    def test_a_newer_complete_version_replaces_an_older_one(self) -> None:
        self.backed_up(FIRST, ["files"], [])
        self.backed_up(SECOND, ["files"], [])
        self.assertEqual(clean(self.application, self.marks), [SECOND, LAST])


if __name__ == "__main__":
    unittest.main()
