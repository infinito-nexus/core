"""The answer of wal_position.sql sorts real servers by how much acknowledged data they hold."""

from __future__ import annotations

import os
import pwd
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SQL = PROJECT_ROOT / "roles" / "svc-db-postgres" / "files" / "sql" / "wal_position.sql"
BINARIES = sorted(Path("/usr/lib/postgresql").glob("*/bin/pg_ctl"))
WAIT_S = 60


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@unittest.skipUnless(BINARIES, "a Postgres server is required")
class TestWalPosition(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="pg-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base)
        self.user: list[str] = []
        if os.geteuid() == 0:
            owner = pwd.getpwnam("postgres")
            os.chown(self.base, owner.pw_uid, owner.pw_gid)
            self.user = [
                "setpriv",
                f"--reuid={owner.pw_uid}",
                f"--regid={owner.pw_gid}",
                "--clear-groups",
            ]
        self.ports = {name: _free_port() for name in ("first", "second")}

    def _run(self, tool: str, *args: str, stdin: str = "") -> str:
        with tempfile.TemporaryFile("w+", encoding="utf-8") as answer:
            done = subprocess.run(
                [*self.user, str(BINARIES[-1].with_name(tool)), *args],
                input=stdin,
                stdout=answer,
                stderr=subprocess.STDOUT,
                cwd=self.base,
                text=True,
                timeout=WAIT_S,
                check=False,
            )
            answer.seek(0)
            output = answer.read()
        self.assertEqual(0, done.returncode, output)
        return output.strip()

    def _start(self, name: str) -> None:
        options = (
            f"-p {self.ports[name]} -k {self.base} -c listen_addresses= -c fsync=off"
        )
        self._run(
            "pg_ctl", "-D", name, "-l", f"{name}.log", "-w", "-o", options, "start"
        )
        self.addCleanup(self._run, "pg_ctl", "-D", name, "-m", "immediate", "stop")

    def _sql(self, name: str, text: str) -> str:
        return self._run(
            "psql",
            *("-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-U", "admin", "-d", "postgres"),
            *("-h", str(self.base), "-p", str(self.ports[name]), "-f", "-"),
            stdin=text,
        )

    def _wait_while(self, name: str, condition: str) -> None:
        self._sql(
            name,
            f"DO $$ BEGIN WHILE {condition} "
            "LOOP PERFORM pg_sleep(0.05); END LOOP; END $$;",
        )

    def _position(self, name: str) -> str:
        return self._sql(name, read_text(str(SQL)))

    def test_newer_data_sorts_higher_and_a_newer_history_highest(self) -> None:
        self._run("initdb", "-D", "first", "-U", "admin", "-A", "trust", "--no-sync")
        self._start("first")
        self._run(
            "pg_basebackup",
            *("-D", "second", "-U", "admin", "-R", "-c", "fast", "--no-sync"),
            *("-h", str(self.base), "-p", str(self.ports["first"])),
        )
        self._start("second")
        self._sql("first", "CREATE TABLE seen (id int);")
        seen = self._sql("first", "SELECT pg_current_wal_insert_lsn();")
        self._wait_while("second", f"pg_last_wal_replay_lsn() < '{seen}'::pg_lsn")
        self._sql("second", "ALTER SYSTEM SET primary_conninfo = '';")
        self._sql("second", "SELECT pg_reload_conf();")
        self._wait_while("second", "EXISTS (SELECT FROM pg_stat_wal_receiver)")
        self._sql("first", "INSERT INTO seen SELECT generate_series(1, 20000);")

        behind, ahead = self._position("second"), self._position("first")
        self.assertRegex(behind, r"^\d{10} 0 \d{20}$")
        self.assertRegex(ahead, r"^\d{10} 1 \d{20}$")
        self.assertLess(behind, ahead)

        self._sql("second", "SELECT pg_promote();")
        self.assertGreater(self._position("second"), self._position("first"))


if __name__ == "__main__":
    unittest.main()
