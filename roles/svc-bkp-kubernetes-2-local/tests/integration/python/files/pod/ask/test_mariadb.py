# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/ask/mariadb.sh roles/svc-bkp-kubernetes-2-local/files/sql/mariadb/** tests/utils/mariadb/backup.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/engine/** utils/kubernetes/backup/**
from __future__ import annotations

import json
import unittest

from tests.utils.mariadb.backup import MariaDBProgramCase
from utils.kubernetes.backup.programs import statement

PROGRAM = "ask/mariadb.sh"


class TestAsk(MariaDBProgramCase, unittest.TestCase):
    def test_the_query_is_about_the_named_database(self) -> None:
        (self.server / "board" / "foreign").touch()
        for name, seen in (("board", ["seen"]), ("notes", [])):
            with self.subTest(name=name):
                done = self.start(
                    PROGRAM, name, statement("mariadb", "foreign.sql"), text=""
                )
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(seen, json.loads(done.stdout))

    def test_a_query_the_server_refuses_ends_with_an_error(self) -> None:
        done = self.start(PROGRAM, "board", "SELECT nothing;", text="")
        self.assertNotEqual(0, done.returncode)
        self.assertEqual("", done.stdout)


if __name__ == "__main__":
    unittest.main()
