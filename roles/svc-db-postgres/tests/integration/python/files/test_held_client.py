# covers: roles/svc-db-postgres/tests/e2e/cli/kubernetes/held_client.sh roles/svc-db-postgres/tests/e2e/cli/kubernetes/held_client/**
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

ROLE = "roles/svc-db-postgres"
SCRIPT = PROJECT_ROOT / ROLE / "tests/e2e/cli/kubernetes/held_client.sh"
PSQL = Path(__file__).parent / "fixtures/psql"
LIMIT_SECONDS = 20


class TestHeldClient(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "login").write_text(
            "HOST=h\nPORT=1\nUSER=u\nPASSWORD=p\nDATABASE=d\n", encoding="utf-8"
        )

    def _words(self, psql: str, mode: str) -> list[tuple[str, int]]:
        """
        Args:
            psql: the name of the stand-in for the SQL client.
            mode: the ``MODE`` of the client.

        Returns:
            Each word the client printed until it works again, with its time.
        """
        shutil.copy(PSQL / psql, self.folder / "psql")
        (self.folder / "psql").chmod(0o700)
        client = subprocess.Popen(
            ["/bin/sh", str(SCRIPT)],
            env={
                "PATH": f"{self.folder}:{Path(sys.executable).parent}:/usr/bin:/bin",
                "STORE": str(self.folder),
                "MODE": mode,
                "RUN_ID": "r1",
                "WAIT_S": "1",
                "SIGNAL_FILE": str(self.folder / "next"),
                "SECRET_FILE": str(self.folder / "login"),
                "STATEMENTS": str(SCRIPT.with_suffix("")),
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
        words = [word for word, _stamp in self._words("_loses_answer.py", "waiting")]
        self.assertEqual(["open", "answered", "closed", "try", "try", "works"], words)

    def test_a_client_that_keeps_arriving_names_its_longest_wait(self) -> None:
        words = dict(self._words("_answers_late_once.py", "arriving"))
        self.assertLessEqual(1000, words["works"] - words["closed"])


if __name__ == "__main__":
    unittest.main()
