# covers: roles/svc-storage-nfs-server/meta/services.yml
"""Unit tests for a whole recovery whose newest generation is not whole."""

from __future__ import annotations

import contextlib
import io
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.administration.recover import full
from utils.recovery.layout import STAMP_FILE


class NotWholeTest(unittest.TestCase):
    def _recover(self, generations: dict[str, bool]) -> tuple[int, str, str]:
        """Recover one repo whose steps all succeed.

        Args:
            generations: whether each generation carries the stamp.

        Returns:
            The exit code, the source that was recovered and what stderr said.
        """
        ran = []

        def fake_run(cmd, check):
            ran.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        err = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "HASH" / "backup-nfs-to-local"
            for generation, whole in generations.items():
                (repo / generation / "files").mkdir(parents=True)
                if whole:
                    (repo / generation / STAMP_FILE).touch()
            with (
                patch.object(full.subprocess, "run", side_effect=fake_run),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err),
            ):
                returncode = full._recover_under(
                    Path(td), "localhost", preview=False, service_backup=False
                )
        return returncode, shlex.join(ran[0]), err.getvalue()

    def test_a_newest_backup_that_is_not_whole_is_recovered_and_named(self):
        returncode, source, said = self._recover(
            {"20260101000000": True, "20260102000000": True, "20260103000000": False}
        )
        self.assertEqual(returncode, 2)
        self.assertIn("20260103000000", source)
        self.assertIn("20260103000000 is not whole", said)
        self.assertIn("backup is 20260102000000", said)

    def test_a_whole_newest_backup_or_a_repo_without_stamps_says_nothing(self):
        for generations in (
            {"20260101000000": False, "20260102000000": True},
            {"20260101000000": False, "20260102000000": False},
        ):
            with self.subTest(generations=generations):
                returncode, source, said = self._recover(generations)
                self.assertEqual(returncode, 0)
                self.assertIn("20260102000000", source)
                self.assertEqual(said, "")


if __name__ == "__main__":
    unittest.main()
