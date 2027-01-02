"""A pulled generation carries the mark of its provider only once all its data is here."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch

from tests.utils.rsync import standin_rsync

from . import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles/svc-bkp-remote-2-local/files/python/pull_specific_host.py"
)
MACHINE = "a" * 64
MARKS = ["own-mark", "manifest.json"]
TYPE = "backup-docker-to-local"
VERSION = "20260101000000"

spec = spec_from_file_location("pull_specific_host", SCRIPT)
pull = module_from_spec(spec)
spec.loader.exec_module(pull)


class TestThePulledGeneration(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.backups = self.root / "backups"
        self.generation = self.backups / MACHINE / TYPE / VERSION

    def answer(self, command: str, **_: object) -> subprocess.CompletedProcess:
        told = ""
        if "sha256sum" in command:
            told = MACHINE
        elif '"find ' in command:
            told = f"{MACHINE}\n{TYPE}\n"
        elif '"ls -d ' in command:
            told = str(self.generation)
        return subprocess.CompletedProcess(command, 0, stdout=told, stderr="")

    def pulled(self, provided: list[str], ends: tuple[int, ...]) -> list[str]:
        """
        Args:
            provided: names of the files beside the data on the provider.
            ends: the exit code of every rsync in order, 0 beyond them.

        Returns:
            What the generation holds here afterwards.
        """
        standin = self.root / f"standin-{len(list(self.root.iterdir()))}"
        standin.mkdir()
        environment = standin_rsync(standin, ends)
        provider = Path(
            f"{environment['STANDIN_RSYNC_HOSTS']}{self.generation}", "volume"
        )
        provider.mkdir(parents=True)
        (provider / "data").write_text("payload")
        for name in provided:
            (provider.parent / name).write_text(f"{name} of the provider")
        with (
            patch.dict(os.environ, environment),
            patch.object(subprocess, "run", side_effect=self.answer),
            patch("time.sleep"),
        ):
            try:
                pull.pull_backups("192.0.2.1", str(self.backups), MARKS)
            except RuntimeError as failure:
                self.assertIn("rsync exit", str(failure))
        return sorted(entry.name for entry in self.generation.iterdir())

    def test_a_finished_generation_arrives_with_its_mark(self) -> None:
        for mark in MARKS:
            with self.subTest(mark=mark):
                self.assertEqual(
                    self.pulled([mark, "notes"], ()), sorted([mark, "notes", "volume"])
                )

    def test_a_generation_without_a_mark_gets_none(self) -> None:
        self.assertEqual(self.pulled(["notes"], ()), ["notes", "volume"])

    def test_a_pull_that_is_cut_off_holds_no_mark(self) -> None:
        self.assertEqual(
            self.pulled(["manifest.json", "notes"], (0, *[30] * 12)), ["notes"]
        )

    def test_a_second_attempt_brings_the_data_and_then_the_mark(self) -> None:
        self.assertEqual(
            self.pulled(["manifest.json"], (30, 0, 30)), ["manifest.json", "volume"]
        )

    def test_a_repeated_pull_that_is_cut_off_takes_the_old_mark_away(self) -> None:
        self.assertIn("manifest.json", self.pulled(["manifest.json"], ()))
        self.assertNotIn(
            "manifest.json", self.pulled(["manifest.json"], (0, *[30] * 12))
        )


if __name__ == "__main__":
    unittest.main()
