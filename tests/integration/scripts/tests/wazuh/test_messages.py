# covers: scripts/tests/wazuh/messages.sh
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "scripts/tests/wazuh/messages.sh"
FIXTURES = Path(__file__).parent / "fixtures"
INDEXER = "indexer-1"


class TestTheProofOfTheMessages(unittest.TestCase):
    def prove(self, ends_with: int) -> int:
        """
        Args:
            ends_with: the exit code of the proof itself.

        Returns:
            The exit code of the script.
        """
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        commands, self.networks = folder / "bin", folder / "networks"
        commands.mkdir()
        self.networks.mkdir()
        for name in ("docker", "python3"):
            shutil.copy(FIXTURES / f"{name}.sh", commands / name)
            (commands / name).chmod(0o755)
        calls = folder / "calls"
        done = subprocess.run(
            ["bash", str(SCRIPT), INDEXER],
            env={
                "PATH": f"{commands}:{os.environ['PATH']}",
                "TMPDIR": str(folder),
                "INFINITO_GHCR_MIRROR_REPOSITORY": "acme/core",
                "WAZUH_TEST_PORT": "9200",
                "FAKE_CALLS": str(calls),
                "FAKE_NETWORKS": str(self.networks),
                "FAKE_PROOF": str(ends_with),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.calls = read_text(str(calls)).splitlines()
        return done.returncode

    def argument(self, name: str) -> str:
        (call,) = [one for one in self.calls if " prove " in one]
        words = call.split()
        return words[words.index(name) + 1]

    def test_the_refused_address_is_beside_the_alertmanager(self) -> None:
        self.assertEqual(0, self.prove(0))
        self.assertEqual("172.20.0.3:9093", self.argument("--alertmanager"))
        stand_in = f"{self.argument('--host')}:{self.argument('--telegram')}"
        self.assertEqual(stand_in, self.argument("--other"))

    def test_nothing_stays_behind_and_a_failure_stays_one(self) -> None:
        for code in (0, 1):
            with self.subTest(code=code):
                self.assertEqual(code, self.prove(code))
                self.assertEqual([], list(self.networks.iterdir()))
                removed = [one for one in self.calls if one.startswith("rm ")]
                self.assertEqual(1, len(removed))
                self.assertNotIn(INDEXER, removed[0])


if __name__ == "__main__":
    unittest.main()
