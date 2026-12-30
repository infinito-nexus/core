from __future__ import annotations

import importlib
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.test_project_sync_scope"
)
APPLICATION_ID = _unit.APPLICATION_ID
PORT = _unit.PORT
project_url = _unit.project_url

ROLES = PROJECT_ROOT / "roles"
CLI_TESTED_VARS = sorted(
    role / ROLE_FILE_VARS_MAIN
    for role in ROLES.iterdir()
    if role.name != APPLICATION_ID
    and (role / "tests" / "e2e" / "cli" / "test.sh").is_file()
    and (role / ROLE_FILE_VARS_MAIN).is_file()
)


class TestProjectSyncScope(unittest.TestCase):
    def test_url_survives_every_cli_tested_role_vars(self) -> None:
        self.assertTrue(CLI_TESTED_VARS)
        for leaked in CLI_TESTED_VARS:
            with self.subTest(role=leaked.parent.parent.name):
                self.assertEqual(project_url(leaked), f"http://127.0.0.1:{PORT}/api")


if __name__ == "__main__":
    unittest.main()
