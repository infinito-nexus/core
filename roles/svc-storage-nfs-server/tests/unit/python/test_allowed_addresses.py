# covers: ansible.cfg group_vars/all/21_wireguard.yml plugins/filter/swarm_ingress_guard.py plugins/lookup/address_plan.py plugins/lookup/mesh_ranges.py utils/networks/plan.py
"""The addresses the NFS server exports the shared state to, per IP flavor."""

from __future__ import annotations

import unittest

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

PREPARE = PROJECT_ROOT / "roles/svc-storage-nfs-server/tasks/01_prepare.yml"
WIREGUARD_VARS = PROJECT_ROOT / "group_vars/all/21_wireguard.yml"
FACT = "svc_storage_nfs_server_allowed_ips"
MESH_POOL = "10.100.0.0/16"
ULA_PREFIX = "fd12:3456:789a::/48"


def _expression() -> str:
    return next(
        facts[FACT]
        for task in load_yaml_any(str(PREPARE), default_if_missing=[])
        if FACT in (facts := task.get("ansible.builtin.set_fact") or {})
    )


def _facts(ipv4: str, ipv6: str) -> dict:
    return {
        "ansible_facts": {
            "default_ipv4": {"address": ipv4},
            "default_ipv6": {"address": ipv6} if ipv6 else {},
        }
    }


HOSTVARS = {
    "nfs": _facts("192.0.2.2", "2001:db8::2"),
    "mgr": _facts("192.0.2.3", "2001:db8::3"),
    "wrk": _facts("192.0.2.4", "2001:db8::4"),
    "old": _facts("192.0.2.5", ""),
}


def _allowed(*nodes: str, ipv6: bool, mesh: bool = False) -> list[str]:
    """Render the allow-list the way the task on the host ``nfs`` does.

    Args:
        nodes: members of the group ``svc-swarm-node``; without one the group
            does not exist.
        ipv6: ``NETWORK_IPV6_ACTIVE``.
        mesh: whether the host runs ``svc-net-wireguard``.
    """
    variables = {
        **{
            key: _trust_as_template(value)
            for key, value in load_yaml_any(str(WIREGUARD_VARS)).items()
        },
        **HOSTVARS["nfs"],
        "NETWORK_IPV6_ACTIVE": ipv6,
        "NETWORK_MESH_POOL": MESH_POOL,
        "NETWORK_ULA_PREFIX": ULA_PREFIX,
        "group_names": ["svc-net-wireguard"] if mesh else [],
        "groups": {"svc-swarm-node": list(nodes)} if nodes else {},
        "hostvars": HOSTVARS,
        "inventory_hostname": "nfs",
    }
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(_expression()))


class TestLegacy(unittest.TestCase):
    def test_a_swarm_exports_to_the_ipv4_address_of_every_node(self):
        self.assertEqual(_allowed("mgr", "wrk", ipv6=False), ["192.0.2.3", "192.0.2.4"])

    def test_a_single_host_exports_to_itself(self):
        self.assertEqual(_allowed(ipv6=False), ["192.0.2.2"])

    def test_a_mesh_adds_its_ipv4_pool_alone(self):
        self.assertEqual(
            _allowed("mgr", ipv6=False, mesh=True), ["192.0.2.3", MESH_POOL]
        )


class TestStandard(unittest.TestCase):
    def test_a_swarm_adds_the_ipv6_address_of_every_node(self):
        self.assertEqual(
            _allowed("mgr", "wrk", ipv6=True),
            ["2001:db8::3", "2001:db8::4", "192.0.2.3", "192.0.2.4"],
        )

    def test_a_single_host_adds_its_own_ipv6_address(self):
        self.assertEqual(_allowed(ipv6=True), ["2001:db8::2", "192.0.2.2"])

    def test_a_mesh_adds_the_ipv6_block_of_the_meshes(self):
        self.assertEqual(
            _allowed("mgr", ipv6=True, mesh=True),
            ["2001:db8::3", "192.0.2.3", MESH_POOL, "fd12:3456:789a:2100::/56"],
        )

    def test_a_node_without_ipv6_stops_the_deploy(self):
        with self.assertRaisesRegex(AnsibleError, "old has no IPv6 default address"):
            _allowed("mgr", "old", ipv6=True)


if __name__ == "__main__":
    unittest.main()
