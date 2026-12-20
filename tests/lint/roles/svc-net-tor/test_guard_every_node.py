from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

VARS_PATH = PROJECT_ROOT / "roles/svc-net-tor" / ROLE_FILE_VARS_MAIN


class TestGuardEveryNode(unittest.TestCase):
    def test_every_guard_entry_declares_whether_only_the_router_binds_it(self) -> None:
        entries = load_yaml_any(str(VARS_PATH))["TOR_EGRESS_GUARDED_PORTS"]
        self.assertTrue(entries)
        for entry in entries:
            with self.subTest(entry=entry):
                self.assertIsInstance(entry.get("router"), bool)


if __name__ == "__main__":
    unittest.main()
