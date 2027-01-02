# covers: roles/web-app-polis/files/python/worker_health.py
from __future__ import annotations

import runpy
import socket
import unittest
import unittest.mock
from types import SimpleNamespace

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-polis/files/python/worker_health.py"


class Database:
    def __init__(self, holder: str) -> None:
        self.holder = holder
        self.asked = ""

    def connect(self, _address: str) -> Database:
        return self

    def cursor(self) -> Database:
        return self

    def execute(self, _statement: str, parameters: tuple[str]) -> None:
        (self.asked,) = parameters

    def fetchone(self) -> tuple[int] | None:
        return (1,) if self.asked == self.holder else None


def healthy(holder: str) -> bool:
    """
    Args:
        holder: the application name of the session that holds the lock.
    """
    database = Database(holder)
    modules = {"psycopg2": SimpleNamespace(connect=database.connect)}
    settings = {"DATABASE_URL": "postgres://database", "MATH_ENV": "prod"}
    with (
        unittest.mock.patch.dict("sys.modules", modules),
        unittest.mock.patch.dict("os.environ", settings),
    ):
        try:
            runpy.run_path(str(SCRIPT))
        except SystemExit as end:
            return not end.code
    raise AssertionError("the check ended without a result")


class TestWorkerHealth(unittest.TestCase):
    def test_only_the_worker_that_holds_the_lock_is_healthy(self) -> None:
        here = socket.gethostname()
        for holder, expected in (
            (f"math-python:prod@{here}", True),
            (f"math-python:prod@not-{here}", False),
            (f"math-python:preprod@{here}", False),
            ("", False),
        ):
            with self.subTest(holder=holder):
                self.assertIs(healthy(holder), expected)


if __name__ == "__main__":
    unittest.main()
