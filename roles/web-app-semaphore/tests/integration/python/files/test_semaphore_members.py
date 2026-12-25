from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from utils.cache.files import read_text

from ._semaphore_fake import (
    PYTHON_DIR,
    WORKSPACE_ID,
)

PSYCOPG2_STUB = """import os, time


def _note(line):
    with open(os.environ["STUB_RECORD"], "a", encoding="utf-8") as handle:
        handle.write(line + "\\n")


class _Cursor:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        _note(sql.split()[0])
        if sql.startswith("SELECT"):
            time.sleep(30)

    def fetchone(self):
        return ("token",)


class _Connection:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return _Cursor()

    def close(self):
        _note("CLOSE")


def connect(**_settings):
    return _Connection()
"""
TERMINATION_HANDLER = "    signal.signal(signal.SIGTERM, _terminate)\n"


class MembersTerminationTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "psycopg2.py").write_text(PSYCOPG2_STUB, encoding="utf-8")
        self.record = self.root / "record"

    def stopped_run(self, script):
        """Args:
        script: the semaphore_members.py to run.

        Returns:
            ``(exit code, statements)`` of a ``remove`` stopped by SIGTERM
            while it waits on the database after the token was minted.
        """
        env = {
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(self.root),
            "STUB_RECORD": str(self.record),
            "WORKSPACE": WORKSPACE_ID,
            "SEMAPHORE_API_URL": "http://127.0.0.1:9/api",
            "SEMAPHORE_ADMIN_USERNAME": "admin",
            "SEMAPHORE_API_TOKEN_NAME": "members",
            "SEMAPHORE_STORE_USERNAME": "store",
            **dict.fromkeys(
                (
                    "SEMAPHORE_DB_HOST",
                    "SEMAPHORE_DB_PORT",
                    "SEMAPHORE_DB",
                    "SEMAPHORE_DB_USER",
                    "SEMAPHORE_DB_PASS",
                ),
                "unused",
            ),
        }
        process = subprocess.Popen(
            [sys.executable, str(script), "remove"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 10
        while "SELECT" not in self.statements():
            self.assertLess(
                time.monotonic(), deadline, "the run never reached the database wait"
            )
            time.sleep(0.05)
        process.send_signal(signal.SIGTERM)
        return process.wait(timeout=10), self.statements()

    def statements(self):
        """Returns:
        The first word of every statement the stub recorded, and CLOSE.
        """
        if not self.record.exists():
            return []
        return self.record.read_text(encoding="utf-8").split()  # nocheck: cache-read

    def test_a_stopped_task_revokes_its_admin_token(self):
        code, statements = self.stopped_run(PYTHON_DIR / "semaphore_members.py")
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertEqual(statements, ["INSERT", "SELECT", "DELETE", "CLOSE"])

    def test_negative_control_without_the_handler_the_token_stays(self):
        source = read_text(str(PYTHON_DIR / "semaphore_members.py"))
        self.assertIn(TERMINATION_HANDLER, source)
        script = self.root / "semaphore_members.py"
        script.write_text(source.replace(TERMINATION_HANDLER, ""), encoding="utf-8")
        code, statements = self.stopped_run(script)
        self.assertEqual(code, -signal.SIGTERM)
        self.assertEqual(statements, ["INSERT", "SELECT"])


if __name__ == "__main__":
    unittest.main()
