# covers: scripts/tests/wazuh/rules.sh scripts/tests/wazuh/indexer/start.sh tests/utils/wazuh/opensearch.yml
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "scripts/tests/wazuh/rules.sh"
FIXTURES = Path(__file__).parent / "fixtures"


class TestTheIndexerOfTheRules(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        commands, networks, calls = (
            folder / name for name in ("bin", "networks", "calls")
        )
        commands.mkdir()
        networks.mkdir()
        for name in ("docker", "python3"):
            shutil.copy(FIXTURES / f"{name}.sh", commands / name)
            (commands / name).chmod(0o755)
        subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": f"{commands}:{os.environ['PATH']}",
                "TMPDIR": str(folder),
                "INFINITO_GHCR_MIRROR_REPOSITORY": "acme/core",
                "WAZUH_LINES_DIR": str(folder / "lines"),
                "WAZUH_LEDGER": str(folder / "ledger.json"),
                "WAZUH_OUT_DIR": str(folder / "out"),
                "WAZUH_TEST_PORT": "9200",
                "FAKE_CALLS": str(calls),
                "FAKE_NETWORKS": str(networks),
                "FAKE_PROOF": "0",
            },
            capture_output=True,
            text=True,
            check=True,
        )
        (started,) = [
            call
            for call in read_text(str(calls)).splitlines()
            if call.startswith("run ") and "--entrypoint" in call
        ]
        self.words = started.split()

    def on_host(self, inside: str) -> Path:
        """
        Args:
            inside: a path in the container.

        Returns:
            The file of this repository that is mounted there.
        """
        for name, given in zip(self.words, self.words[1:], strict=False):
            if name == "--volume":
                source, target, _ = given.split(":")
                if inside == target or inside.startswith(f"{target}/"):
                    return Path(source + inside.removeprefix(target))
        raise AssertionError(f"nothing is mounted at {inside}")

    def test_it_starts_with_files_of_the_repository(self) -> None:
        start = self.words[self.words.index("--entrypoint") + 1]
        self.assertTrue(os.access(self.on_host(start), os.X_OK))
        self.assertTrue(self.on_host(self.words[-1]).is_file())


if __name__ == "__main__":
    unittest.main()
