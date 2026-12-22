from __future__ import annotations

import hashlib
import importlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.platform_monitoring import agent_key_line

_unit = importlib.import_module("tests.unit.python.utils.test_platform_monitoring")
WORKSPACE = _unit.WORKSPACE

AGENT_SCRIPT = b"#!/bin/sh\necho '<<<check_mk>>>'\n"


class AgentKeyTests(unittest.TestCase):
    KEY = _unit.AgentKeyTests.KEY

    def test_the_forced_command_names_its_workspace_before_the_agent(self):
        line = agent_key_line(self.KEY, "192.0.2.7", WORKSPACE)
        forced = re.match(r'command="([^"]*)"', line).group(1)
        printed = subprocess.run(
            ["/bin/sh", "-c", forced.replace("exec check_mk_agent", "echo AGENT")],
            capture_output=True,
            check=True,
            text=True,
        ).stdout
        self.assertEqual(printed, f"<<<infinito_workspace>>>\nws-{WORKSPACE}\nAGENT\n")


class AgentDownloadTests(unittest.TestCase):
    def fetch(self, digest):
        """Args:
        digest: the ``sha256:`` checksum the download has to match.

        Returns:
            ``(returncode, installed)``: the exit of the real ``get_url``
            module fetching ``AGENT_SCRIPT`` and whether it reached its
            destination.
        """
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "check_mk_agent.linux")
            source.write_bytes(AGENT_SCRIPT)
            dest = Path(tmp, "check_mk_agent")
            run = subprocess.run(
                [
                    str(Path(sys.executable).parent / "ansible"),
                    "localhost",
                    "-c",
                    "local",
                    "-i",
                    "localhost,",
                    "-m",
                    "ansible.builtin.get_url",
                    "-a",
                    f"url=file://{source} dest={dest} checksum=sha256:{digest}",
                ],
                cwd=tmp,
                env={
                    **os.environ,
                    "HOME": tmp,
                    "ANSIBLE_HOME": tmp,
                    "ANSIBLE_LOCAL_TEMP": tmp,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            return run.returncode, dest.exists()

    def test_the_platform_digest_admits_the_agent(self):
        self.assertEqual(
            self.fetch(hashlib.sha256(AGENT_SCRIPT).hexdigest()), (0, True)
        )

    def test_negative_control_a_wrong_digest_is_refused(self):
        code, installed = self.fetch("ab" * 32)
        self.assertNotEqual(code, 0)
        self.assertFalse(installed)


if __name__ == "__main__":
    unittest.main()
