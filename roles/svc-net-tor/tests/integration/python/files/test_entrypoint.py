from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-net-tor/files/shell/entrypoint.sh"
RECORD = Path(__file__).parent / "fixtures" / "record.sh"
ADDRESS = "10.0.0.1"
TOR_ARGS = ["-f", "/etc/tor/torrc", "--Nickname", "two words"]


class TestTorEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("tor", "chutney.sh"):
            (root / name).symlink_to(RECORD)
        self.log = root / "calls.log"
        self.env = {
            "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_FAIL": "",
            "TOR_CHUTNEY_SCRIPT_PATH": str(root / "chutney.sh"),
            "TOR_CHUTNEY_ADDRESS": ADDRESS,
        }

    def start(self, **env: str) -> tuple[int, int]:
        """
        Args:
            env: variables the container runs with beside those of ``setUp``.

        Returns:
            The process id the entrypoint was started with and its exit status.
        """
        with subprocess.Popen(
            ["sh", str(SCRIPT), *TOR_ARGS],
            env={**self.env, **env},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as process:
            process.communicate(timeout=20)
        return process.pid, process.returncode

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        lines = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        return [shlex.split(line) for line in lines]

    def test_the_public_flavor_hands_the_container_process_to_tor(self) -> None:
        pid, code = self.start(TOR_FLAVOR="public")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls(), [[str(pid), "tor", *TOR_ARGS]])

    def test_the_chutney_flavor_brings_its_network_up_before_tor(self) -> None:
        pid, code = self.start(TOR_FLAVOR="chutney")
        self.assertEqual(code, 0)
        calls = self.calls()
        self.assertEqual([call[1] for call in calls], ["chutney.sh", "tor"])
        self.assertEqual(calls[0][2], "run")
        self.assertIn(ADDRESS, calls[0])
        self.assertEqual(calls[1], [str(pid), "tor", *TOR_ARGS])

    def test_tor_stays_down_while_the_chutney_network_does_not_come_up(self) -> None:
        _pid, code = self.start(TOR_FLAVOR="chutney", STUB_FAIL="chutney.sh")
        self.assertNotEqual(code, 0)
        self.assertEqual([call[1] for call in self.calls()], ["chutney.sh"])

    def test_without_a_flavor_tor_does_not_fall_back_to_the_public_network(
        self,
    ) -> None:
        _pid, code = self.start()
        self.assertNotEqual(code, 0)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
