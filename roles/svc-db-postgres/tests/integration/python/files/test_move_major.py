# covers: roles/svc-db-postgres/files/shell/move_major.sh roles/svc-db-postgres/tests/integration/python/fixtures/postgres_tools.sh
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-db-postgres/files/shell/move_major.sh"
TESTS = PROJECT_ROOT / "roles/svc-db-postgres/tests/integration/python"
STAND_IN = TESTS / "fixtures" / "postgres_tools.sh"
TOOLS = (
    "initdb",
    "pg_ctl",
    "pg_dump",
    "pg_dumpall",
    "pg_isready",
    "postgres",
    "psql",
    "vacuumdb",
)
CONFIGURATION = ("pg_hba.conf", "pg_ident.conf", "postgresql.auto.conf")


class TestMoveMajor(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.old = self.base / "stage" / "old"
        for directory in (self.old, self.base / "bin"):
            directory.mkdir(parents=True)
        for tool in TOOLS:
            (self.base / "bin" / tool).symlink_to(STAND_IN)
        (self.old / "PG_VERSION").write_text("18\n", encoding="utf-8")
        for name in CONFIGURATION:
            (self.old / name).write_text(f"{name} of the app\n", encoding="utf-8")
        self.answer("old", postgres="", taiga="public|story|2\npublic|user|40\n")
        self.answer("new", postgres="", taiga="public|story|2\npublic|user|40\n")

    def answer(self, side: str, **databases: str) -> None:
        """Args:
        side: "old" or "new", the server that answers.
        databases: database name to its tables and row counts.
        """
        (self.base / side).mkdir(exist_ok=True)
        for name, rows in databases.items():
            (self.base / side / name).write_text(rows, encoding="utf-8")

    def move(self) -> subprocess.CompletedProcess[str]:
        """Returns:
        The finished script.
        """
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": f"{self.base / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "STUB_ROOT": str(self.base),
                "STAGE": str(self.base / "stage"),
                "ASSETS": "/move/assets",
                "SUPERUSER": "taiga",
                "START_SECONDS": "1",
                "SWITCH_SECONDS": "7",
                "MAX_LOCKS": "256",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_equal_answers_are_reported_with_their_counts(self) -> None:
        done = self.move()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("VERIFIED: 2 databases, 2 tables, 42 rows", done.stdout)

    def test_every_start_and_stop_of_the_new_server_waits_as_long_as_told(self) -> None:
        self.move()
        self.assertEqual(["7"] * 4, read_text(str(self.base / "waits")).splitlines())

    def test_a_lost_row_or_table_is_no_success(self) -> None:
        for rows in ("public|story|2\npublic|user|39\n", "public|story|2\n"):
            with self.subTest(rows=rows):
                self.answer("new", taiga=rows)
                done = self.move()
                self.assertNotEqual(0, done.returncode)
                self.assertNotIn("VERIFIED", done.stdout)
                self.assertIn("public|user|40", done.stderr)
                self.assertFalse((self.base / "stage" / "new").exists())

    def test_a_dump_that_breaks_off_is_no_success(self) -> None:
        (self.base / "broken").touch()
        done = self.move()
        self.assertNotEqual(0, done.returncode)
        self.assertNotIn("VERIFIED", done.stdout)
        self.assertIn("could not read", done.stderr)
        self.assertNotIn("initdb", done.stderr)

    def test_a_load_that_breaks_off_gives_its_room_back(self) -> None:
        for step in ("full", "broken"):
            with self.subTest(step=step):
                (self.base / step).touch()
                self.assertNotEqual(0, self.move().returncode)
                self.assertFalse((self.base / "stage" / "new").exists())
                self.assertTrue((self.old / "PG_VERSION").is_file())
                (self.base / step).unlink()

    def test_a_failing_initdb_gives_its_reason(self) -> None:
        (self.base / "full").touch()
        done = self.move()
        self.assertNotEqual(0, done.returncode)
        self.assertIn("No space left on device", done.stderr)

    def test_a_refused_start_gives_its_reason_and_no_statement(self) -> None:
        (self.base / "refuses").touch()
        done = self.move()
        self.assertNotEqual(0, done.returncode)
        self.assertIn("refuses to start", done.stderr)
        self.assertNotIn("ALTER ROLE", done.stderr)

    def test_a_silent_old_server_ends_the_wait(self) -> None:
        (self.base / "silent").touch()
        done = self.move()
        self.assertNotEqual(0, done.returncode)
        self.assertIn("did not start on the copy", done.stderr)
        self.assertFalse((self.base / "stage" / "new").exists())

    def test_databases_of_the_new_cluster_are_replaced_with_their_settings(
        self,
    ) -> None:
        self.answer("old", template1="")
        self.answer("new", template1="")
        done = self.move()
        self.assertEqual(0, done.returncode, done.stderr)
        loaded = read_text(str(self.base / "loaded")).splitlines()
        self.assertEqual(
            [
                "ALTER ROLE taiga WITH SUPERUSER;",
                "CREATE ROLE reader;",
                "replaced postgres",
                "created taiga",
                "replaced template1",
            ],
            loaded,
        )

    def test_the_access_rules_of_the_application_come_along(self) -> None:
        self.assertEqual(0, self.move().returncode)
        for name in CONFIGURATION:
            moved = self.base / "stage" / "new" / name
            self.assertEqual(f"{name} of the app\n", read_text(str(moved)))


if __name__ == "__main__":
    unittest.main()
