# covers: roles/web-app-matrix/files/python/realign_user_password.py roles/web-app-matrix/tests/unit/python/files/fixtures/**

from __future__ import annotations

import io
import sqlite3
import sys
import tempfile
import types
import unittest.mock
from pathlib import Path
from typing import Self

from utils.cache.files import read_text

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-matrix/files/python/realign_user_password.py"
FIXTURES = Path(__file__).parent / "fixtures"
CONFIG = """
database:
  name: psycopg2
  args: {user: a-user, password: a-password, database: a-database, host: a-host, cp_min: 1, cp_max: 5}
"""


class _Cursor:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.cursor = connection.cursor()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.cursor.close()

    def execute(self, statement: str, values: tuple) -> None:
        self.cursor.execute(statement.replace("%s", "?"), values)

    @property
    def rowcount(self) -> int:
        return self.cursor.rowcount


class _Connection:
    def __init__(self, path: Path) -> None:
        self.connection = sqlite3.connect(path)

    def __enter__(self) -> Self:
        self.connection.__enter__()
        return self

    def __exit__(self, *error: object) -> None:
        self.connection.__exit__(*error)

    def cursor(self) -> _Cursor:
        return _Cursor(self.connection)

    def close(self) -> None:
        self.connection.close()


class TestRealignUserPassword(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name, "users.db")
        self.config = Path(folder.name, "homeserver.yaml")
        self.config.write_text(CONFIG)
        self.access: list[dict] = []
        with sqlite3.connect(self.database) as connection:
            connection.executescript(read_text(str(FIXTURES / "users.sql")))
        connection.close()

    def run_script(self, name: str, given: str) -> None:
        def connect(**access: object) -> _Connection:
            self.access.append(access)
            return _Connection(self.database)

        module = types.ModuleType("realign_user_password")
        driver = types.SimpleNamespace(connect=connect)
        with (
            unittest.mock.patch.dict(sys.modules, {"psycopg2": driver}),
            unittest.mock.patch.object(
                sys, "argv", ["realign", str(self.config), name]
            ),
            unittest.mock.patch.object(sys, "stdin", io.StringIO(given)),
        ):
            exec(compile(read_text(str(SCRIPT)), str(SCRIPT), "exec"), module.__dict__)
            module.main()

    def hashes(self) -> dict[str, str]:
        connection = sqlite3.connect(self.database)
        self.addCleanup(connection.close)
        return dict(connection.execute(read_text(str(FIXTURES / "hashes.sql"))))

    def test_only_the_named_account_gets_the_hash(self) -> None:
        self.run_script("@bot:a.test", "new\n")
        self.assertEqual(self.hashes(), {"@bot:a.test": "new", "@me:a.test": "old"})

    def test_it_connects_as_synapse_does_without_the_pool_settings(self) -> None:
        self.run_script("@bot:a.test", "new")
        self.assertEqual(
            self.access,
            [
                {
                    "user": "a-user",
                    "password": "a-password",
                    "database": "a-database",
                    "host": "a-host",
                }
            ],
        )

    def test_an_unknown_account_and_an_empty_hash_stop_it(self) -> None:
        for name, given in (("@nobody:a.test", "new"), ("@bot:a.test", "\n")):
            with self.subTest(name=name), self.assertRaises(SystemExit) as stopped:
                self.run_script(name, given)
            self.assertTrue(stopped.exception.code)
        self.assertEqual(set(self.hashes().values()), {"old"})


if __name__ == "__main__":
    unittest.main()
