"""The manager entrypoint opens the agent ports to both families, and closes them again."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-wazuh/files/shell/manager-entrypoint.sh"
DUAL_STACK = {"WAZUH_MANAGER_DUAL_STACK": "yes"}
OPTIONS = {
    "https": ["<dual_stack>yes</dual_stack>"],
    "legacy": ["<ipv6>yes</ipv6>"],
    "auth": ["<ipv6>yes</ipv6>"],
}
SHIPPED = """<!--
  Wazuh - Manager - Default configuration.
-->

<wazuh_config>
  <remote>
    <https>
      <port>1517</port>
      <bind_addr>0.0.0.0</bind_addr>
    </https>

    <legacy>
      <enabled>yes</enabled>
      <port>1514</port>
      <local_ip>0.0.0.0</local_ip>
    </legacy>
  </remote>

  <indexer>
    <hosts>
      <host>https://wazuh.indexer:9200</host>
    </hosts>
  </indexer>

  <!-- Configuration for wazuh-manager-authd -->
  <auth>
    <disabled>no</disabled>
    <port>1515</port>
  </auth>

  <cluster>
    <port>1516</port>
    <bind_addr>127.0.0.1</bind_addr>
  </cluster>

</wazuh_config>
"""


class TestTheAgentPortsFollowTheRoleNetwork(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.conf = root / "wazuh-manager.conf"
        self.conf.write_text(SHIPPED)
        self.script = root / "manager-entrypoint.sh"
        self.script.write_text(
            read_text(str(SCRIPT))
            .replace("/etc/wazuh-manager/wazuh-manager.conf", str(self.conf))
            .replace("/var/wazuh-manager", str(root / "manager"))
            .replace("exec /entrypoint.sh", "exec true")
        )

    def _start(self, env: dict[str, str]) -> str:
        """
        Args:
            env: what the container adds to the environment.

        Returns:
            The configuration the image's own entrypoint finds.
        """
        subprocess.run(
            ["bash", str(self.script)],
            env={"PATH": os.environ["PATH"], **env},
            capture_output=True,
            check=True,
        )
        return self.conf.read_text()  # nocheck: cache-read tempdir fixture

    def _options(self, conf: str) -> dict[str, list[str]]:
        """
        Args:
            conf: the configuration.

        Returns:
            The family options each listener's section holds.
        """
        return {
            section: re.findall(
                r"<(?:dual_stack|ipv6)>.*",
                conf.partition(f"<{section}>")[2].partition(f"</{section}>")[0],
            )
            for section in OPTIONS
        }

    def test_an_ipv4_network_leaves_the_configuration_alone(self) -> None:
        self.assertEqual(SHIPPED, self._start({}))

    def test_a_dual_stack_network_opens_the_three_agent_ports(self) -> None:
        self.assertEqual(OPTIONS, self._options(self._start(DUAL_STACK)))

    def test_a_restart_does_not_repeat_the_options(self) -> None:
        first = self._start(DUAL_STACK)
        self.assertEqual(first, self._start(DUAL_STACK))

    def test_a_return_to_ipv4_restores_the_shipped_configuration(self) -> None:
        self._start(DUAL_STACK)
        self.assertEqual(SHIPPED, self._start({}))

    def test_a_dual_stack_start_without_a_configuration_fails(self) -> None:
        self.conf.unlink()
        with self.assertRaises(subprocess.CalledProcessError):
            self._start(DUAL_STACK)


if __name__ == "__main__":
    unittest.main()
