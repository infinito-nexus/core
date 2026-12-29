"""What a deploy believes about the copy of one instance."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-db-mariadb/files/shell/instance_state.sh"
MARKS = ("seeded", "diverged", "partial")


class TestInstanceState(unittest.TestCase):
    def _state(self, *marks: str, database: bool = True) -> str:
        """Args:
        marks: the marks that lie in the data directory.
        database: whether the system tables of a database exist.
        """
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            if database:
                (data / "mysql").mkdir()
            for mark in marks:
                (data / mark).touch()
            return subprocess.run(
                ["/bin/sh", str(SCRIPT), tmp, *(str(data / mark) for mark in MARKS)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()

    def test_a_directory_without_a_database_is_empty(self) -> None:
        self.assertEqual("empty", self._state(database=False))
        self.assertEqual("empty", self._state("seeded", database=False))

    def test_a_full_copy_is_ready(self) -> None:
        self.assertEqual("ready", self._state("seeded"))

    def test_a_database_that_never_joined_is_data(self) -> None:
        self.assertEqual("data", self._state())

    def test_a_diverged_or_half_copy_never_counts_as_a_full_one(self) -> None:
        for mark in ("diverged", "partial"):
            with self.subTest(mark=mark):
                self.assertEqual("empty", self._state("seeded", mark))


if __name__ == "__main__":
    unittest.main()
