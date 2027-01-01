# covers: roles/svc-db-redis/files/shell/faults/held_client/** roles/svc-db-postgres/tests/e2e/cli/kubernetes/held_client.sh
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

from ._cluster import free_port

SCRIPT = PROJECT_ROOT / "roles/svc-db-postgres/tests/e2e/cli/kubernetes/held_client.sh"
STATEMENTS = PROJECT_ROOT / "roles/svc-db-redis/files/shell/faults/held_client"
STAYS = Path(__file__).parent / "fixtures/nc/_stays_open.py"
HOST = "127.0.0.1"
WORD = "word-of-the-test"
LIMIT_SECONDS = 25


@unittest.skipUnless(shutil.which("redis-server"), "needs a redis-server")
class TestHeldClient(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.port = free_port()
        (self.folder / "login").write_text(
            f"HOST={HOST}\nPORT={self.port}\nUSER=default\nPASSWORD={WORD}\nDATABASE=0\n",
            encoding="utf-8",
        )
        shutil.copy(STAYS, self.folder / "nc")
        (self.folder / "nc").chmod(0o700)
        (self.folder / "redis.conf").write_text(
            f"bind {HOST}\nport {self.port}\ndir {self.folder}\nrequirepass {WORD}\n",
            encoding="utf-8",
        )
        self.server = self._server()

    def _server(self) -> subprocess.Popen[bytes]:
        server = subprocess.Popen(
            ["redis-server", str(self.folder / "redis.conf")],
            stdout=subprocess.DEVNULL,
        )
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        return server

    def _words(self, mode: str) -> list[str]:
        """
        Args:
            mode: the ``MODE`` of the client.

        Returns:
            Each word the client printed until it works again. Its server is
            gone, and back at once, when it has opened its connection.
        """
        client = subprocess.Popen(
            ["/bin/sh", str(SCRIPT)],
            env={
                "PATH": f"{self.folder}:{Path(sys.executable).parent}:/usr/bin:/bin",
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
            if word == "open":
                self.server.kill()
                self.server.wait()
                self.server = self._server()
            if word == "works":
                break
        return found

    def test_it_learns_that_its_connection_is_gone(self) -> None:
        self.assertEqual(["open", "closed", "works"], self._words("waiting"))


if __name__ == "__main__":
    unittest.main()
