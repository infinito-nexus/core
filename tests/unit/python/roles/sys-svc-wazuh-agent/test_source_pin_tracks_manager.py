import hashlib
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

MANAGER_SERVICES = PROJECT_ROOT / "roles" / "web-app-wazuh" / ROLE_FILE_META_SERVICES
AGENT_VARS = PROJECT_ROOT / "roles" / "sys-svc-wazuh-agent" / ROLE_FILE_VARS_MAIN
SHA256_SIZE = hashlib.sha256().digest_size


class TestSourcePinTracksManager(unittest.TestCase):
    def test_the_manager_version_has_an_agent_source_pin(self):
        version = load_yaml_any(str(MANAGER_SERVICES))["manager"]["version"]
        pins = load_yaml_any(str(AGENT_VARS))["WAZUH_AGENT_SOURCE_PINS"]
        self.assertIn(
            version,
            pins,
            f"web-app-wazuh runs Wazuh {version}, but sys-svc-wazuh-agent has no "
            f"WAZUH_AGENT_SOURCE_PINS['{version}'], so the Arch agent build would "
            "stop before downloading; pin it as the agent README describes",
        )

    def test_every_pin_carries_a_source_hash_and_deps(self):
        pins = load_yaml_any(str(AGENT_VARS))["WAZUH_AGENT_SOURCE_PINS"]
        for version, pin in pins.items():
            with self.subTest(version=version):
                self.assertTrue(pin["deps"])
                for digest in [pin["source"], *pin["deps"].values()]:
                    self.assertEqual(bytes.fromhex(digest).hex(), digest)
                    self.assertEqual(len(bytes.fromhex(digest)), SHA256_SIZE)


if __name__ == "__main__":
    unittest.main()
