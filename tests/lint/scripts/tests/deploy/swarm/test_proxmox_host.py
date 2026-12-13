from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.tests.swarm import proxmox_host

LAB_COMPOSE = PROJECT_ROOT / "compose" / "swarm" / "compose.yml"


class TestProxmoxLab(unittest.TestCase):
    def test_the_host_is_a_lab_service_behind_its_own_profile(self) -> None:
        (service,) = [
            body
            for body in load_yaml_any(str(LAB_COMPOSE))["services"].values()
            if "PROXMOX_NODE" in str(body.get("container_name"))
        ]
        self.assertEqual(service["profiles"], [proxmox_host.PROFILE])


if __name__ == "__main__":
    unittest.main()
