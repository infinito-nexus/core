# covers: ** reason: it loads a library through ctypes, which observe cannot record
from __future__ import annotations

import os
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

APP = "web-app-keycloak"
VARS = PROJECT_ROOT / "roles" / APP / ROLE_FILE_VARS_MAIN
LOGO = b"<svg/>"
CHANGED_LOGO = b"<svg />"


class _Design(LookupBase):
    def __init__(self, logo, title):
        super().__init__()
        self._design = {"logo": logo, "title": title}

    def run(self, terms, variables=None, **kwargs):
        return [self._design]


def version(logo: str | bool, title: str) -> str:
    """
    Args:
        logo: the absolute path of the logo, or False without a replacement.
        title: the title of the brand.

    Returns:
        The rendered ``KEYCLOAK_DESIGN_BRAND_VERSION``.
    """
    declared = DataLoader().load_from_file(str(VARS), trusted_as_template=True)
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name == "design":
            return _Design(logo, title)
        return real_get(name, *args, **kwargs)

    variables = {"application_id": APP, "KEYCLOAK_DESIGN_ON_FRAME": "#ffffff"}
    with unittest.mock.patch.object(lookup_loader, "get", side_effect=get):
        return Templar(loader=DataLoader(), variables=variables).template(
            declared["KEYCLOAK_DESIGN_BRAND_VERSION"]
        )


class TestBrandVersion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.logo = self._logo("first", LOGO, 1_000_000_000)

    def _logo(self, clone: str, content: bytes, moment: int) -> str:
        path = Path(self._tmp.name) / clone / "logo.svg"
        path.parent.mkdir()
        path.write_bytes(content)
        os.utime(path, (moment, moment))
        return str(path)

    def test_a_fresh_clone_in_another_folder_keeps_the_version(self) -> None:
        second = self._logo("second", LOGO, 1_700_000_000)
        self.assertEqual(version(second, "Brand"), version(self.logo, "Brand"))

    def test_a_changed_logo_changes_the_version(self) -> None:
        changed = self._logo("changed", CHANGED_LOGO, 1_000_000_000)
        self.assertNotEqual(version(changed, "Brand"), version(self.logo, "Brand"))

    def test_a_removed_logo_changes_the_version(self) -> None:
        self.assertNotEqual(version(False, "Brand"), version(self.logo, "Brand"))

    def test_a_changed_title_changes_the_version(self) -> None:
        self.assertNotEqual(version(self.logo, "Other"), version(self.logo, "Brand"))


if __name__ == "__main__":
    unittest.main()
