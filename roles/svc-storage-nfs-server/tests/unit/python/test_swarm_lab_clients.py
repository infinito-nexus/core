# covers: roles/svc-storage-nfs-server/** utils/** group_vars/** plugins/** library/** templates/** inventories/development/swarm.yml default.env
from __future__ import annotations

import ipaddress
import unittest

from ansible.errors import AnsibleFilterError
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any
from utils.env.parser import parse_static_env

from . import PROJECT_ROOT
from ._clients import SETTING, allowed_clients, role_filters

INVENTORY = PROJECT_ROOT / "inventories" / "development" / "swarm.yml"
SUBNET_KEY = "INFINITO_SWARM_LAB_SUBNET"
MESH_NODES = ["10.100.0.1", "10.100.0.2"]


def _lab_clients(environment: dict[str, str]) -> list[str]:
    """
    Args:
        environment: the environment variables of the deploying process.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )

    def lookup(kind: str, name: str) -> str:
        if kind != "env":
            raise AssertionError(f"unexpected lookup: {kind}")
        return environment.get(name, "")

    extra = [
        env.from_string(entry).render(lookup=lookup)
        for entry in load_yaml_any(str(INVENTORY))[SETTING]
    ]
    return allowed_clients(MESH_NODES, extra)


class TestSwarmLabClients(unittest.TestCase):
    def test_the_controller_on_the_lab_bridge_is_admitted(self):
        shipped = parse_static_env(PROJECT_ROOT / "default.env")[SUBNET_KEY]
        for subnet in (shipped, "10.160.3.0/24"):
            bridge = str(next(ipaddress.ip_network(subnet).hosts()))
            with self.subTest(subnet=subnet, bridge=bridge):
                clients = _lab_clients({SUBNET_KEY: subnet})
                self.assertTrue(role_filters()["nfs_admits"](clients, bridge))

    def test_a_lab_without_its_subnet_is_stopped(self):
        with self.assertRaisesRegex(AnsibleFilterError, SETTING):
            _lab_clients({})


if __name__ == "__main__":
    unittest.main()
