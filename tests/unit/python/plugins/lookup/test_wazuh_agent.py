from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from plugins.lookup.wazuh_agent import LookupModule
from utils.roles.applications.services.wazuh import (
    AGENT_ACTIVE_RECONNECTS,
    AGENT_ID,
    AGENT_TIME_RECONNECT,
)


def _run(hostname: str, terms=(), groups=None):
    calls: list = []

    def _config(terms, **_k):
        calls.append(terms)
        return ["vault-agent-key"]

    lm = LookupModule()
    lm._loader = mock.MagicMock()
    lm._templar = mock.MagicMock(template=lambda value: value)
    with mock.patch("plugins.lookup.wazuh_agent.lookup_loader") as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(run=_config)
        result = lm.run(
            list(terms),
            variables={
                "inventory_hostname": hostname,
                "DOMAIN_PRIMARY": "infinito.test",
                "groups": groups
                if groups is not None
                else {"web-app-wazuh": [hostname]},
            },
        )
    assert calls == [["web-app-wazuh", "secrets.credentials.agent_key"]], calls
    return result if terms else result[0]


class TestWazuhAgent(unittest.TestCase):
    def test_local_host_is_named_after_the_primary_domain(self):
        for hostname in ("localhost", "127.0.0.1"):
            with self.subTest(hostname=hostname):
                self.assertEqual(_run(hostname)["name"], "infinito.test")

    def test_remote_host_keeps_its_inventory_name(self):
        self.assertEqual(_run("node1.example.org")["name"], "node1.example.org")

    def test_entry_carries_id_key_and_reconnect_interval(self):
        self.assertEqual(
            _run("localhost"),
            {
                "id": AGENT_ID,
                "name": "infinito.test",
                "key": "vault-agent-key",
                "time_reconnect": AGENT_TIME_RECONNECT,
                "active_window": AGENT_TIME_RECONNECT * AGENT_ACTIVE_RECONNECTS,
            },
        )

    def test_every_swarm_node_gets_its_own_entry(self):
        groups = {
            "web-app-wazuh": ["mgr-01"],
            "svc-swarm-node": ["mgr-01", "node-02", "node-03"],
        }
        entries = _run("mgr-01", ("mgr-01", "node-02", "node-03"), groups)
        self.assertEqual([e["name"] for e in entries], ["mgr-01", "node-02", "node-03"])
        self.assertEqual(
            (entries[0]["id"], entries[0]["key"]), (AGENT_ID, "vault-agent-key")
        )
        self.assertEqual(len({e["id"] for e in entries}), 3)
        self.assertEqual(len({e["key"] for e in entries}), 3)

    def test_an_inventory_without_a_manager_host_fails(self):
        lm = LookupModule()
        lm._templar = mock.MagicMock()
        with self.assertRaisesRegex(AnsibleError, "web-app-wazuh"):
            lm.run([], variables={"inventory_hostname": "localhost", "groups": {}})

    def test_a_node_reads_the_entry_the_manager_registers_for_it(self):
        groups = {"web-app-wazuh": ["mgr-01"], "svc-swarm-node": ["mgr-01", "node-02"]}
        registered = _run("mgr-01", ("node-02",), groups)[0]
        self.assertEqual(_run("node-02", groups=groups), registered)


if __name__ == "__main__":
    unittest.main()
