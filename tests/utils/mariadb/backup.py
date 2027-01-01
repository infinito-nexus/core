from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from utils import PROJECT_ROOT
from utils.kubernetes.backup.replay import Calls, central
from utils.kubernetes.backup.settings import Central

FILES = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local/files"
TOOLS = (
    PROJECT_ROOT
    / "roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/engine"
)
OWNER = "board-login"
OLD, NEW = "old rows", "new rows"


class MariaDBProgramCase:
    """One program of the central MariaDB, beside a stand-in for its server."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.server = self.root / "engine"
        self.server.mkdir()
        self.give("board", OWNER, OLD)
        self.give("notes", "notes-login", OLD)

    def give(self, name: str, owner: str, text: str) -> Path:
        """
        Args:
            name: the name of a database of the server.
            owner: the login it belongs to.
            text: its rows.
        """
        folder = self.server / name
        folder.mkdir()
        (folder / "owner").write_text(owner)
        (folder / "text").write_text(text)
        (folder / "code").write_text(f"code trigger of {name}\ncode view of {name}\n")
        return folder

    def rows(self) -> dict[str, str]:
        return {
            path.parent.name: path.read_text()  # nocheck: cache-read  own file
            for path in self.server.glob("*/text")
        }

    def calls(self, text: str) -> Calls:
        """
        Args:
            text: the SQL of a restore of the database ``board``.

        Returns:
            What the restore starts for it.
        """
        digest = hashlib.sha256(text.encode()).hexdigest()
        return central(
            Central("svc-db-mariadb", "mariadb", "mariadb", "board"), digest, ()
        )

    def start(
        self, program: str, *given: str, text: str
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            program: its path below the programs for a pod.
            given: its arguments.
            text: its input.
        """
        return subprocess.run(
            ["/bin/bash", str(FILES / "shell/pod" / program), *given],
            env={
                "PATH": f"{TOOLS}:{os.environ['PATH']}",
                "ENGINE": str(self.server),
                "STATEMENTS": str(FILES / "sql"),
                "CALLS": str(self.root / "calls"),
                "IS_SILENT": "",
                "STUCK": "",
            },
            input=text,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
