# covers: cli/administration/inventory/provision/ula.py utils/cache/yaml.py utils/networks/ula.py
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.administration.inventory.provision.ula import ensure_ula_prefix
from utils.cache.yaml import load_yaml_any
from utils.networks.ula import ula_prefix_error

_GENERATE = "cli.administration.inventory.provision.ula.generate_ula_prefix"


class TestEnsureUlaPrefix(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.host_vars = Path(self._tmp.name) / "host_vars"
        self.host_vars.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _held(self, host):
        return load_yaml_any(str(self.host_vars / f"{host}.yml"))["NETWORK_ULA_PREFIX"]

    def test_a_new_inventory_gets_a_valid_generated_prefix(self):
        prefix = ensure_ula_prefix(self.host_vars / "localhost.yml")
        self.assertIsNone(ula_prefix_error(prefix))
        self.assertEqual(self._held("localhost"), prefix)

    def test_a_held_prefix_stays(self):
        (self.host_vars / "localhost.yml").write_text(
            "NETWORK_ULA_PREFIX: fd3c:9a51:7e02::/48\nkeep: me\n", encoding="utf-8"
        )
        with mock.patch(_GENERATE) as generate:
            self.assertEqual(
                ensure_ula_prefix(self.host_vars / "localhost.yml"),
                "fd3c:9a51:7e02::/48",
            )
        generate.assert_not_called()
        self.assertEqual(
            load_yaml_any(str(self.host_vars / "localhost.yml"))["keep"], "me"
        )

    def test_an_empty_value_is_replaced(self):
        (self.host_vars / "localhost.yml").write_text(
            'NETWORK_ULA_PREFIX: ""\n', encoding="utf-8"
        )
        with mock.patch(_GENERATE, return_value="fd11:2233:4455::/48"):
            ensure_ula_prefix(self.host_vars / "localhost.yml")
        self.assertEqual(self._held("localhost"), "fd11:2233:4455::/48")

    def test_a_new_host_takes_the_prefix_of_its_deployment(self):
        (self.host_vars / "node-a.yml").write_text("other: value\n", encoding="utf-8")
        (self.host_vars / "node-b.yml").write_text(
            "NETWORK_ULA_PREFIX: fd3c:9a51:7e02::/48\n", encoding="utf-8"
        )
        with mock.patch(_GENERATE) as generate:
            ensure_ula_prefix(self.host_vars / "node-c.yml")
        generate.assert_not_called()
        self.assertEqual(self._held("node-c"), "fd3c:9a51:7e02::/48")

    def test_a_new_host_takes_the_prefix_of_a_directory_form_sibling(self):
        (self.host_vars / "node-a").mkdir()
        (self.host_vars / "node-a" / "network.yml").write_text(
            "NETWORK_ULA_PREFIX: fd3c:9a51:7e02::/48\n", encoding="utf-8"
        )
        with mock.patch(_GENERATE) as generate:
            ensure_ula_prefix(self.host_vars / "node-b.yml")
        generate.assert_not_called()
        self.assertEqual(self._held("node-b"), "fd3c:9a51:7e02::/48")

    def test_an_invalid_sibling_prefix_is_refused_and_not_copied(self):
        for invalid in ("fd00::/48", "fd3c:9a51:7e02:5::/64", "2001:db8::/48"):
            with self.subTest(prefix=invalid):
                sibling = self.host_vars / "node-a.yml"
                sibling.write_text(f"NETWORK_ULA_PREFIX: {invalid}\n", encoding="utf-8")
                with self.assertRaises(ValueError) as raised:
                    ensure_ula_prefix(self.host_vars / "node-b.yml")
                self.assertIn(str(sibling), str(raised.exception))
                self.assertFalse((self.host_vars / "node-b.yml").exists())

    def test_a_second_run_changes_nothing(self):
        first = ensure_ula_prefix(self.host_vars / "localhost.yml")
        self.assertEqual(ensure_ula_prefix(self.host_vars / "localhost.yml"), first)


if __name__ == "__main__":
    unittest.main()
