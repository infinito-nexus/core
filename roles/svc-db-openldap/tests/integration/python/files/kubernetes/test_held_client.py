# covers: roles/svc-db-openldap/tests/e2e/cli/kubernetes/held_client/** roles/svc-db-postgres/tests/e2e/cli/kubernetes/held_client.sh
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from tests.utils.wait import within
from utils import PROJECT_ROOT

from ._cluster import (
    ADMINISTRATOR,
    PASSWORDS,
    SUFFIX,
    Cluster,
    is_missing_a_program,
    tree,
)

SCRIPT = PROJECT_ROOT / "roles/svc-db-postgres/tests/e2e/cli/kubernetes/held_client.sh"
STATEMENTS = PROJECT_ROOT / "roles/svc-db-openldap/tests/e2e/cli/kubernetes/held_client"
DIRECTORY = "a" * 16
OPENED = 25
LIMIT_SECONDS = 40


@unittest.skipIf(is_missing_a_program(), "needs slapd and namespaces of its own")
class TestHeldClient(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        cluster = Cluster(self.folder)
        self.addCleanup(cluster.kill)
        self.server = cluster.instances[-1]
        self.assertEqual(0, self.server.load(DIRECTORY, tree(3)).returncode)
        self._start()
        self.assertTrue(self.server.add("failover-check"))
        (self.folder / "login").write_text(
            f"HOST={self.server.address}\nPORT={self.server.port}\n"
            f"USER={ADMINISTRATOR}\nPASSWORD={PASSWORDS['root_password']}\n"
            f"BASE_DN={SUFFIX}\n",
            encoding="utf-8",
        )

    def _start(self) -> None:
        self.server.start(DIRECTORY, is_writer=True)
        self.assertTrue(within(OPENED, self.server.is_open))

    def _words(self, mode: str, last: str) -> list[str]:
        """
        Args:
            mode: the ``MODE`` of the client.
            last: the word after which its server is gone, and back at once.

        Returns:
            Each word the client printed until it works again.
        """
        client = subprocess.Popen(
            ["/bin/sh", str(SCRIPT)],
            env={
                "PATH": os.environ["PATH"],
                "MODE": mode,
                "RUN_ID": "r1",
                "WAIT_S": "60",
                "SIGNAL_FILE": str(self.folder / "next"),
                "SECRET_FILE": str(self.folder / "login"),
                "STATEMENTS": str(STATEMENTS),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(client.stdout.close)
        self.addCleanup(client.wait)

        def end() -> None:
            if client.poll() is None:
                os.killpg(client.pid, signal.SIGKILL)

        self.addCleanup(end)
        limit = threading.Timer(LIMIT_SECONDS, end)
        self.addCleanup(limit.cancel)
        limit.start()
        found = []
        for line in client.stdout:
            word, _, stamp = line.strip().partition(" ")
            if stamp.isdigit() and word != "try":
                found.append(word)
            if word == last:
                self.server.end()
                self._start()
            if word == "works":
                break
        return found

    def test_one_that_waits_learns_that_its_connection_is_gone(self) -> None:
        self.assertEqual(["open", "closed", "works"], self._words("waiting", "open"))

    def test_one_that_asks_again_gets_its_answer(self) -> None:
        (self.folder / "next").touch()
        self.assertEqual(
            ["open", "answered", "closed", "works"], self._words("next", "answered")
        )


if __name__ == "__main__":
    unittest.main()
