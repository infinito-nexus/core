from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-romm/files/shell/start.sh"
ALEMBIC_STUB = """#!/usr/bin/env bash
echo "alembic $* in $(basename "${PWD}")" >>"${LOG}"
exit "${ALEMBIC_STATUS}"
"""
PYTHON_STUB = """#!/usr/bin/env bash
echo "python $(basename "$1") with ${ROMM_ADMIN_PASSWORD}" >>"${LOG}"
"""
INIT_STUB = """#!/usr/bin/env bash
echo "init with ${ROMM_ADMIN_PASSWORD-no password}, ${PYTHONPATH}" >>"${LOG}"
"""


class TestTheServerStartsAfterItsAccount(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "log"
        (self.root / "backend").mkdir()
        self._stub("bin/alembic", ALEMBIC_STUB)
        self._stub("bin/python3", PYTHON_STUB)
        self._stub("init", INIT_STUB)
        self.script = self.root / "scripts" / "start.sh"
        self.script.parent.mkdir()
        self.script.write_text(
            read_text(str(SCRIPT))
            .replace("cd /backend", f"cd {self.root / 'backend'}")
            .replace(" /init", f" {self.root / 'init'}")
        )

    def _stub(self, name: str, body: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)

    def _start(self, alembic_status: int) -> tuple[int, list[str]]:
        """
        Args:
            alembic_status: what the database migration exits with.

        Returns:
            The exit status of the script and the calls it made, in order.
        """
        done = subprocess.run(
            ["bash", str(self.script)],
            env={
                "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                "LOG": str(self.log),
                "ALEMBIC_STATUS": str(alembic_status),
                "PYTHONPATH": "/image",
                "ROMM_ADMIN_PASSWORD": "admin-1",
            },
            capture_output=True,
            check=False,
        )
        return (
            done.returncode,
            self.log.read_text().splitlines(),  # nocheck: cache-read tempdir fixture
        )

    def test_the_server_never_sees_the_password_of_the_account(self) -> None:
        self.assertEqual(
            (
                0,
                [
                    "alembic upgrade head in backend",
                    "python admin_account.py with admin-1",
                    f"init with no password, {self.root / 'scripts'}/services:/image",
                ],
            ),
            self._start(0),
        )

    def test_a_failed_migration_starts_nothing(self) -> None:
        self.assertEqual((3, ["alembic upgrade head in backend"]), self._start(3))


if __name__ == "__main__":
    unittest.main()
