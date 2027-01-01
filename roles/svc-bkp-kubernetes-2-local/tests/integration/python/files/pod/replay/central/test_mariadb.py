# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/replay/central/mariadb.sh roles/svc-bkp-kubernetes-2-local/files/sql/mariadb/** tests/utils/mariadb/backup.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/engine/** utils/kubernetes/backup/**
from __future__ import annotations

import unittest

from tests.utils.mariadb.backup import NEW, OLD, OWNER, MariaDBProgramCase

BEFORE = {"board": OLD, "notes": OLD}


class TestReplay(MariaDBProgramCase, unittest.TestCase):
    def test_the_rows_wait_in_a_new_database_of_the_same_owner(self) -> None:
        program, *given = self.calls(NEW).fill
        fresh = given[2]
        done = self.start(program, *given, text=NEW)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual({**BEFORE, fresh: NEW}, self.rows())
        owner = self.server / fresh / "owner"
        self.assertEqual(OWNER, owner.read_text())  # nocheck: cache-read  own file

    def test_rows_that_arrive_cut_leave_nothing(self) -> None:
        program, *given = self.calls(NEW).fill
        done = self.start(program, *given, text=NEW[:-1])
        self.assertNotEqual(0, done.returncode)
        self.assertIn("did not arrive complete", done.stderr)
        self.assertEqual(BEFORE, self.rows())

    def test_rows_never_run_with_the_login_of_an_administrator(self) -> None:
        (self.server / "board" / "owner").write_text("root")
        program, *given = self.calls(NEW).fill
        done = self.start(program, *given, text=NEW)
        self.assertNotEqual(0, done.returncode)
        self.assertIn("an administrator owns", done.stderr)
        self.assertEqual(BEFORE, self.rows())


if __name__ == "__main__":
    unittest.main()
