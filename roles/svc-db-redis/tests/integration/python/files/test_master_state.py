"""Whether an instance may answer for the data before a node is forgotten."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-db-redis/files/shell/master_state.sh"
CLI = Path(__file__).with_name("fixtures") / "redis" / "cli_stub.sh"


class TestMasterState(unittest.TestCase):
    def _ask(self, partial: bool = False) -> tuple[int, str]:
        """Args:
        partial: whether the first copy of the instance is unfinished.
        """
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "answers").mkdir()
            (base / "answers" / ".INFO").write_text("role:master\n", encoding="utf-8")
            shutil.copy(CLI, base / "redis-cli")
            (base / "redis-cli").chmod(0o755)
            if partial:
                (base / ".infinito-ha-partial").touch()
            done = subprocess.run(
                ["/bin/sh", str(SCRIPT)],
                env={
                    "FAKE_DIR": tmp,
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "REDIS_HA_CONF": str(base / "redis.conf"),
                    "REDIS_HA_PORT": "6379",
                    "REDIS_PASSWORD": "own",
                },
                capture_output=True,
                text=True,
                check=False,
            )
        return done.returncode, done.stdout

    def test_a_complete_instance_says_its_role(self) -> None:
        self.assertEqual((0, "role:master\n"), self._ask())

    def test_an_unfinished_copy_never_answers_for_the_data(self) -> None:
        self.assertEqual((1, ""), self._ask(partial=True))


if __name__ == "__main__":
    unittest.main()
