from __future__ import annotations

import unittest.mock as mock
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

VARS = PROJECT_ROOT / "roles" / "sys-front-inj-legal" / ROLE_FILE_VARS_MAIN
SETTINGS = "INJ_LEGAL_CONFIG"


class _Applications(LookupBase):
    def __init__(self, tree: dict[str, Any]) -> None:
        """
        Args:
            tree: the merged ``applications`` tree.
        """
        super().__init__()
        self.tree = tree

    def run(self, terms, variables=None, **kwargs):
        return [self.tree]


def script_settings(
    names: tuple[str, ...], tree: dict[str, Any], variables: dict[str, Any]
) -> dict[str, Any]:
    """
    Args:
        names: the settings of the consent script to render.
        tree: the merged ``applications`` tree.
        variables: the play variables of the site.

    Returns:
        Those settings as the site gets them.
    """
    role = DataLoader().load_from_file(str(VARS), trusted_as_template=True)
    own = {name: value for name, value in role.items() if name != SETTINGS}
    templar = Templar(loader=DataLoader(), variables={**own, **variables})
    original = lookup_loader.get

    def get(name, *args, **kwargs):
        return (
            _Applications(tree)
            if name == "applications"
            else original(name, *args, **kwargs)
        )

    with mock.patch.object(lookup_loader, "get", side_effect=get):
        return templar.template({name: role[SETTINGS][name] for name in names})
