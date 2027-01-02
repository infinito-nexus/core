# covers: ansible.cfg plugins/lookup/legal_storage.py roles/sys-front-inj-legal/vars/main.yml utils/legal/**
from __future__ import annotations

import unittest
from typing import Any

from tests.unit.python.plugins.lookup._script_settings import script_settings
from tests.unit.python.utils.legal._fixtures import applications

SITE = "web-app-gitea"


def _removable(storage: list[dict[str, Any]], deployed: list[str]) -> dict[str, Any]:
    """
    Args:
        storage: the storage entries the site declares.
        deployed: the roles of the host.

    Returns:
        The settings of the site that say what a decline removes.
    """
    tree = applications()
    tree[SITE]["legal"]["storage"] = storage
    return script_settings(("remove", "remove_keys"), tree, {"group_names": deployed})


class TestLegalStorage(unittest.TestCase):
    def test_a_decline_removes_cookies_and_storage_keys_of_the_statistics(self) -> None:
        storage = [
            {"name": name, "kind": kind, "category": category}
            for name, kind, category in (
                ("_pk_id.*", "cookie", "statistics"),
                ("session", "cookie", "essential"),
                ("device*", "local_storage", "statistics"),
                ("theme", "local_storage", "preferences"),
                ("visit", "session_storage", "statistics"),
            )
        ]
        self.assertEqual(
            _removable(storage, [SITE]),
            {
                "remove": ["_pk_id.*"],
                "remove_keys": {
                    "local_storage": ["device*"],
                    "session_storage": ["visit"],
                },
            },
        )
        nothing = {"local_storage": [], "session_storage": []}
        self.assertEqual(
            _removable(storage, ["web-app-idle"]),
            {"remove": [], "remove_keys": nothing},
        )


if __name__ == "__main__":
    unittest.main()
