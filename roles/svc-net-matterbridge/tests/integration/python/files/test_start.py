# covers: roles/svc-net-matterbridge/files/shell/start.sh
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/svc-net-matterbridge"
PROGRAMS = Path(__file__).parent / "fixtures"


class TestStart(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        for program in PROGRAMS.glob("*.sh"):
            (self.folder / program.stem).symlink_to(program)

    def started(self, refusals: int, addresses: list[str]) -> list[str]:
        """Run the script with stand-ins for wget, sleep and the bridge.

        Args:
            refusals: how often each address refuses before it answers.
            addresses: what the bridge waits for.

        Returns:
            The lines the container logs.
        """
        return subprocess.run(
            [
                "bash",
                str(ROLE / "files/shell/start.sh"),
                "bridge.toml",
                str(ROLE / "files/awk/hide_token.awk"),
                *addresses,
            ],
            env={
                "PATH": f"{self.folder}:{os.environ['PATH']}",
                "SEEN": str(self.folder),
                "REFUSALS": str(refusals),
            },
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        ).stdout.splitlines()

    def test_the_bridge_starts_after_every_chat_answered(self) -> None:
        self.assertEqual(
            self.started(2, ["http://chat/a", "http://room/b"]),
            [
                *["waiting for http://chat/a"] * 2,
                *["waiting for http://room/b"] * 2,
                "bridge -nocolor -conf bridge.toml",
                "Token: hidden",
            ],
        )

    def test_a_bridge_without_chats_starts_at_once(self) -> None:
        self.assertEqual(
            self.started(9, []),
            ["bridge -nocolor -conf bridge.toml", "Token: hidden"],
        )


if __name__ == "__main__":
    unittest.main()
