# covers: plugins/filter/swarm/workspace_topology.py
from __future__ import annotations

import unittest

from plugins.filter.swarm.workspace_topology import (
    FilterModule,
    swarm_workspace_findings,
)

NODES = ["mgr-01", "wrk-01", "wrk-02"]


class TestSwarmWorkspaceFindings(unittest.TestCase):
    def test_a_swarm_inventory_with_every_node_passes(self):
        self.assertEqual(swarm_workspace_findings("active", NODES, "swarm", NODES), [])

    def test_a_compose_inventory_on_a_compose_platform_passes(self):
        self.assertEqual(
            swarm_workspace_findings("inactive", [], "compose", ["platform"]), []
        )

    def test_negative_control_a_flattened_swarm_inventory_fails_on_mode_and_nodes(self):
        findings = swarm_workspace_findings("active", NODES, "compose", ["platform"])
        self.assertEqual(len(findings), 2)
        for node in NODES:
            self.assertIn(node, findings[1])

    def test_negative_control_a_missing_worker_fails(self):
        findings = swarm_workspace_findings("active", NODES, "swarm", NODES[:2])
        self.assertEqual(len(findings), 1)
        self.assertIn("wrk-02", findings[0])

    def test_negative_control_a_swarm_inventory_on_a_compose_platform_fails(self):
        self.assertEqual(
            len(swarm_workspace_findings("inactive", [], "swarm", NODES)), 1
        )

    def test_the_filter_is_registered(self):
        self.assertIs(
            FilterModule().filters()["swarm_workspace_findings"],
            swarm_workspace_findings,
        )


if __name__ == "__main__":
    unittest.main()
