import shutil
import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.validate.etc_hosts import (
    validate_etc_hosts_entries,
)
from cli.administration.inventory.validate.loaders import load_inventory_files

HOST_VARS = (
    "applications:\n"
    "  sys-hostname:\n"
    "    services:\n"
    "      hosts:\n"
    "        self_resolve: true\n"
    "        entries:\n"
)


class TestValidateEtcHostsEntries(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "host_vars").mkdir()

    def tearDown(self):
        shutil.rmtree(self.root)

    def errors(self, entries: str) -> list[str]:
        (self.root / "host_vars" / "hotel.yml").write_text(
            HOST_VARS + entries, encoding="utf-8"
        )
        return validate_etc_hosts_entries(load_inventory_files(self.root))

    def test_valid_entries_pass(self):
        self.assertEqual(
            self.errors(
                "          - ip: 192.168.178.20\n"
                "            names: [nas.lan, printer.lan]\n"
            ),
            [],
        )

    def test_an_invalid_ip_names_the_file_and_the_entry(self):
        errors = self.errors(
            "          - ip: 192.168.178.20\n"
            "            names: [nas.lan]\n"
            "          - ip: nas\n"
            "            names: [printer.lan]\n"
        )
        self.assertEqual(len(errors), 1)
        self.assertIn("hotel.yml", errors[0])
        self.assertIn("sys-hostname.services.hosts.entries[1].ip", errors[0])

    def test_an_entry_without_names_is_reported(self):
        self.assertEqual(len(self.errors("          - ip: 10.0.0.1\n")), 1)

    def test_a_templated_entry_is_left_to_the_deploy(self):
        self.assertEqual(
            self.errors(
                '          - ip: "{{ LAN_NAS_IP }}"\n'
                "            names: [nas.lan]\n"
            ),
            [],
        )

    def test_a_templated_entry_keeps_the_index_of_the_next_one(self):
        errors = self.errors(
            '          - ip: "{{ LAN_NAS_IP }}"\n'
            "            names: [nas.lan]\n"
            "          - ip: 10.0.0.1\n"
            "            names: []\n"
        )
        self.assertEqual(len(errors), 1)
        self.assertIn("entries[1].names", errors[0])

    def test_an_inventory_without_the_role_passes(self):
        (self.root / "host_vars" / "hotel.yml").write_text(
            "applications:\n  web-app-gitea: {}\n", encoding="utf-8"
        )
        self.assertEqual(
            validate_etc_hosts_entries(load_inventory_files(self.root)), []
        )


if __name__ == "__main__":
    unittest.main()
