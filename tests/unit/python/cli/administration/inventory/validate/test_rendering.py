# covers: ansible.cfg plugins/filter/** plugins/lookup/** utils/**
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ansible.template import trust_as_template

from cli.administration.inventory.validate.rendering import (
    host_templar,
    inventory_sources,
    read_inventory,
)


class TestHostTemplar(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "servers.yml").write_text(
            "all:\n"
            "  hosts:\n"
            "    shop:\n"
            "      defaults_service_provider:\n"
            "        company: {title: Default, city: Berlin}\n"
            "      service_provider:\n"
            "        company: {title: Own}\n",
            encoding="utf-8",
        )
        (root / "notes.yml").write_text("other: 1\n", encoding="utf-8")
        self.sources = inventory_sources(root, None)

    def test_only_files_with_hosts_are_inventories(self):
        self.assertEqual(
            [Path(source).name for source in self.sources], ["servers.yml"]
        )

    def test_own_values_lie_over_the_defaults_as_in_a_deploy(self):
        loader, inventory, manager = read_inventory(self.sources, None)
        variables = manager.get_vars(host=inventory.get_host("shop"))
        company = host_templar(loader, variables, {}, []).template(
            trust_as_template("{{ service_provider.company }}")
        )
        self.assertEqual(company, {"title": "Own", "city": "Berlin"})


if __name__ == "__main__":
    unittest.main()
