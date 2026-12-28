# covers: group_vars/all/00_general.yml locale/** plugins/lookup/** roles/web-svc-legal/locale/** roles/web-svc-menu/files/menu_i18n.yml roles/web-svc-menu/meta/services.yml utils/**
from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

DEFINITION = PROJECT_ROOT / "roles" / "web-svc-menu" / ROLE_FILE_META_SERVICES


def _keys(entries: dict) -> set[str]:
    """
    Args:
        entries: entry id mapped to its spec.

    Returns:
        Every label key the entries and their children name.
    """
    keys: set[str] = set()
    for spec in entries.values():
        keys |= {spec[name] for name in ("label", "description") if name in spec}
        keys |= _keys(spec.get("children") or {})
    return keys


class TestMenuCatalogue(unittest.TestCase):
    def test_the_shipped_catalogues_join_and_hold_every_label_of_the_menu(self) -> None:
        variables = {"playbook_dir": str(PROJECT_ROOT)}
        loader = DataLoader()
        catalogue = lookup_loader.get(
            "menu_catalogue",
            loader=loader,
            templar=Templar(loader=loader, variables=variables),
        ).run([], variables=variables)[0]

        entries = load_yaml_any(str(DEFINITION))["menu"]["entries"]
        self.assertEqual(_keys(entries) - set(catalogue["en"]), set())


if __name__ == "__main__":
    unittest.main()
