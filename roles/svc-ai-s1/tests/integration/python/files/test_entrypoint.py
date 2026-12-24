from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-ai-s1/files/shell/entrypoint.sh"
RECORD = Path(__file__).parent / "fixtures" / "record.sh"
SERVERS = {"laya": "laya-serve", "torch": "jeff", "onnx": "jeff"}


class TestEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in set(SERVERS.values()):
            (root / name).symlink_to(RECORD)
        self.log = root / "calls.log"
        self.env = {
            "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_FAIL": "",
        }

    def start(self, **env: str) -> tuple[int, int, list[str]]:
        """
        Args:
            env: the variables the image bakes in.

        Returns:
            The process id the entrypoint was started with, its exit status
            and one ``<process id> <program> <arguments>`` line per call.
        """
        self.log.write_text("")
        with subprocess.Popen(
            ["bash", str(SCRIPT)],
            env={**self.env, **env},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as process:
            process.communicate(timeout=20)
        calls = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        return process.pid, process.returncode, calls

    def test_the_server_of_the_flavor_takes_over_the_container_process(self) -> None:
        for flavor, server in SERVERS.items():
            with self.subTest(flavor=flavor):
                pid, code, calls = self.start(S1_FLAVOR=flavor)
                self.assertEqual((code, calls), (0, [f"{pid} {server}"]))

    def test_an_image_without_a_baked_flavor_starts_no_server(self) -> None:
        _pid, code, calls = self.start()
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
