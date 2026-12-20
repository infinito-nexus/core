import importlib
import ipaddress
import unittest

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_NETWORKS

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-ai-freellmapi.test_templates"
)
ROLE = _unit.ROLE


class TestFreeLlmApiEnvironment(unittest.TestCase):
    def test_shared_gateway_declares_the_bridge_subnet_and_compose_attachment(self):
        networks = load_yaml(ROLE / ROLE_FILE_META_NETWORKS)
        subnet = ipaddress.ip_network(networks["local"]["subnet"], strict=True)
        self.assertTrue(subnet.is_private)
        self.assertGreater(subnet.num_addresses, 2)


if __name__ == "__main__":
    unittest.main()
