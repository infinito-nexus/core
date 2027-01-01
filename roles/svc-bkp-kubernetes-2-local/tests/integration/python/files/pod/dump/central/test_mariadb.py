# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/dump/central/mariadb.sh tests/utils/mariadb/backup.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/engine/** utils/kubernetes/backup/**
from __future__ import annotations

import shutil
import unittest

from tests.utils.mariadb.backup import OLD, MariaDBProgramCase

PROGRAM = "dump/central/mariadb.sh"


class TestDump(MariaDBProgramCase, unittest.TestCase):
    def test_the_dump_holds_the_rows_and_the_programs_of_one_database(self) -> None:
        done = self.start(PROGRAM, "board", text="")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(
            [OLD, "code trigger of board", "code view of board"],
            [
                line
                for line in done.stdout.splitlines()
                if line and not line.startswith("--")
            ],
        )

    def test_a_dump_of_a_missing_database_ends_with_an_error(self) -> None:
        shutil.rmtree(self.server / "board")
        self.assertNotEqual(0, self.start(PROGRAM, "board", text="").returncode)


if __name__ == "__main__":
    unittest.main()
