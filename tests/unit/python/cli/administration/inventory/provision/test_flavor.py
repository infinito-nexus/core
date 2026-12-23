# covers: cli/administration/inventory/provision/flavor.py utils/cache/yaml.py
import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.provision.flavor import ensure_flavor
from utils.cache.yaml import load_yaml_any


class TestEnsureFlavor(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.host_vars_file = Path(self._tmp.name) / "host_vars" / "localhost.yml"
        self.host_vars_file.parent.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _held(self):
        return load_yaml_any(str(self.host_vars_file))

    def test_a_new_inventory_gets_standard(self):
        self.assertEqual(
            ensure_flavor(self.host_vars_file, new_inventory=True), ["ipv6", "ipv4"]
        )
        self.assertEqual(self._held()["NETWORK_IP_FAMILIES"], ["ipv6", "ipv4"])

    def test_an_existing_inventory_keeps_the_group_vars_flavor(self):
        self.host_vars_file.write_text("keep: me\n", encoding="utf-8")
        self.assertEqual(ensure_flavor(self.host_vars_file, new_inventory=False), [])
        self.assertEqual(self._held(), {"keep": "me"})

    def test_a_held_flavor_stays_in_a_new_inventory(self):
        self.host_vars_file.write_text(
            "NETWORK_IP_FAMILIES: [ipv4]\nkeep: me\n", encoding="utf-8"
        )
        self.assertEqual(
            ensure_flavor(self.host_vars_file, new_inventory=True), ["ipv4"]
        )
        self.assertEqual(self._held(), {"NETWORK_IP_FAMILIES": ["ipv4"], "keep": "me"})

    def test_a_second_run_on_the_now_existing_inventory_keeps_standard(self):
        ensure_flavor(self.host_vars_file, new_inventory=True)
        self.assertEqual(
            ensure_flavor(self.host_vars_file, new_inventory=False), ["ipv6", "ipv4"]
        )


if __name__ == "__main__":
    unittest.main()
