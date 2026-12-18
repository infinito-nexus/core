from __future__ import annotations

import hashlib
import hmac
import unittest
import unittest.mock as mock

from utils.roles.applications.services.wazuh import AGENT_ID
from utils.roles.applications.services.wazuh import agents as wazuh_agents


class TestAgentIdentity(unittest.TestCase):
    def test_the_manager_host_keeps_its_id_and_the_vault_key(self):
        self.assertEqual(wazuh_agents.agent_id("mgr-01", "mgr-01"), AGENT_ID)
        self.assertEqual(wazuh_agents.agent_key("k" * 64, "mgr-01", "mgr-01"), "k" * 64)

    def test_a_further_node_derives_a_stable_id_and_key(self):
        first = wazuh_agents.agent_id("node-02", "mgr-01")
        self.assertEqual(first, wazuh_agents.agent_id("node-02", "mgr-01"))
        self.assertGreaterEqual(int(first), wazuh_agents.NODE_ID_BASE)
        key = wazuh_agents.agent_key("k" * 64, "node-02", "mgr-01")
        self.assertEqual(
            key, hmac.new(b"k" * 64, b"node-02", hashlib.sha256).hexdigest()
        )
        self.assertRegex(key, r"^[A-Za-z0-9]{64}$")

    def test_adding_a_node_renumbers_no_other(self):
        before = wazuh_agents.agent_ids(["mgr-01", "node-02"], "mgr-01")
        after = wazuh_agents.agent_ids(["mgr-01", "node-02", "node-03"], "mgr-01")
        self.assertEqual({host: after[host] for host in before}, before)

    def test_two_hosts_on_one_id_fail(self):
        with (
            mock.patch.object(wazuh_agents, "agent_id", return_value="1234"),
            self.assertRaisesRegex(ValueError, "same ID 1234"),
        ):
            wazuh_agents.agent_ids(["node-02", "node-03"], "mgr-01")


if __name__ == "__main__":
    unittest.main()
