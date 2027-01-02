from __future__ import annotations

import importlib
import re
import subprocess
import unittest

from utils.platform_monitoring import agent_key_line

_unit = importlib.import_module("tests.unit.python.utils.test_platform_monitoring")
WORKSPACE = _unit.WORKSPACE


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


if __name__ == "__main__":
    unittest.main()
