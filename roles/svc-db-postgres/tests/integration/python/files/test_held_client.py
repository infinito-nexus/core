# covers: roles/svc-db-postgres/tests/e2e/cli/kubernetes/held_client.sh roles/svc-db-postgres/tests/e2e/cli/kubernetes/held_client/** roles/svc-db-mariadb/tests/e2e/cli/kubernetes/held_client/** utils/roles/db/faults/__main__.py
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from utils.roles.db.faults.__main__ import ENGINES, scripts_of

PROGRAMS = {"mariadb": "mariadb", "postgres": "psql"}
CLIENTS = Path(__file__).parent / "fixtures/psql"
LIMIT_SECONDS = 20


class TestHeldClient(unittest.TestCase):
    def _prepare(self, engine: str) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for name, text in scripts_of(ENGINES[engine]).items():
            (self.folder / name).write_text(text, encoding="utf-8")
        (self.folder / "login").write_text(
            "HOST=h\nPORT=1\nUSER=u\nPASSWORD=p\nDATABASE=d\n", encoding="utf-8"
        )

    def _words(self, engine: str, stand_in: str, mode: str) -> list[tuple[str, int]]:
        """
        Args:
            engine: the engine whose client the program starts.
            stand_in: the name of the stand-in for the SQL client.
            mode: the ``MODE`` of the client.

        Returns:
            Each word the client printed until it works again, with its time.
        """
        self._prepare(engine)
        program = self.folder / PROGRAMS[engine]
        shutil.copy(CLIENTS / stand_in, program)
        program.chmod(0o700)
        client = subprocess.Popen(
            ["/bin/sh", str(self.folder / "held.sh")],
            env={
                "PATH": f"{self.folder}:{Path(sys.executable).parent}:/usr/bin:/bin",
                "STORE": str(self.folder),
                "MODE": mode,
                "RUN_ID": "r1",
                "WAIT_S": "1",
                "SIGNAL_FILE": str(self.folder / "next"),
                "SECRET_FILE": str(self.folder / "login"),
                "STATEMENTS": str(self.folder),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.addCleanup(client.stdout.close)
        self.addCleanup(client.wait)
        self.addCleanup(client.kill)
        limit = threading.Timer(LIMIT_SECONDS, client.kill)
        self.addCleanup(limit.cancel)
        limit.start()
        found = []
        for line in client.stdout:
            word, _, stamp = line.strip().partition(" ")
            if stamp.isdigit():
                found.append((word, int(stamp)))
            if word == "works":
                break
        return found

    def test_it_works_again_when_only_the_answer_to_its_write_was_lost(self) -> None:
        for engine in PROGRAMS:
            with self.subTest(engine):
                seen = self._words(engine, "_loses_answer.py", "waiting")
                self.assertEqual(
                    ["open", "answered", "closed", "try", "try", "works"],
                    [word for word, _stamp in seen],
                )

    def test_a_client_that_keeps_arriving_names_its_longest_wait(self) -> None:
        for engine in PROGRAMS:
            with self.subTest(engine):
                words = dict(self._words(engine, "_answers_late_once.py", "arriving"))
                self.assertLessEqual(1000, words["works"] - words["closed"])


if __name__ == "__main__":
    unittest.main()
