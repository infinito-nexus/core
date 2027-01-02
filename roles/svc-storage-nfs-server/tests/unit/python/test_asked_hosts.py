from __future__ import annotations

import unittest

from ._clients import allowed_clients, lookup_runs, shipped_extra

NODES = "svc_storage_nfs_server_node_addresses"
CONTROLLER = "svc_storage_nfs_server_controller_address"
SERVER = "storage"
ADDRESSES = {
    SERVER: "10.0.0.2",
    "manager": "10.0.0.10",
    "worker": "10.0.0.11",
    "mount-only": "10.0.0.12",
}


def _clients(groups: dict[str, list[str]]) -> list[str]:
    """
    Args:
        groups: the hosts of every inventory group.
    """
    return allowed_clients(
        [ADDRESSES[host] for host, _ in lookup_runs(NODES, groups, SERVER)],
        shipped_extra(),
    )


class TestAskedHosts(unittest.TestCase):
    def test_every_swarm_node_is_admitted_with_its_own_address(self):
        self.assertEqual(
            _clients({"svc-swarm-node": ["manager", "worker"]}),
            ["10.0.0.10", "10.0.0.11"],
        )

    def test_a_host_that_mounts_outside_the_swarm_is_admitted(self):
        for groups in (
            {"svc-storage-nfs-client": ["mount-only"]},
            {
                "svc-swarm-node": ["manager"],
                "svc-storage-nfs-client": ["manager", "mount-only"],
            },
        ):
            with self.subTest(groups=groups):
                self.assertIn("10.0.0.12", _clients(groups))

    def test_a_host_in_both_groups_is_asked_once(self):
        hosts = ["manager", "worker"]
        runs = lookup_runs(
            NODES, {"svc-swarm-node": hosts, "svc-storage-nfs-client": hosts}, SERVER
        )
        self.assertEqual([host for host, _ in runs], hosts)

    def test_a_server_without_nodes_admits_itself(self):
        for groups in ({}, {"svc-swarm-node": [], "svc-storage-nfs-client": []}):
            with self.subTest(groups=groups):
                self.assertEqual(_clients(groups), ["10.0.0.2"])

    def test_every_host_answers_with_its_own_interpreter(self):
        groups = {"svc-swarm-node": ["manager", "worker"]}
        self.assertEqual(
            lookup_runs(NODES, groups, SERVER),
            [("manager", "/manager/python"), ("worker", "/worker/python")],
        )
        self.assertEqual(
            lookup_runs(CONTROLLER, groups, SERVER),
            [("localhost", "/controller/python")],
        )


if __name__ == "__main__":
    unittest.main()
