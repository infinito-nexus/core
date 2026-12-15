from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-shopware.test_oidc_admin_link"
)
CLIENT_WRITE = _unit.CLIENT_WRITE
SUBJECT = _unit.SUBJECT
_task = _unit._task
_tasks = _unit._tasks


class TestTheAdminIsLinkedToItsKeycloakUser(unittest.TestCase):
    def test_keycloak_is_asked_before_the_client_is_written(self):
        tasks = _tasks()
        self.assertLess(tasks.index(_task(SUBJECT)), tasks.index(_task(CLIENT_WRITE)))


if __name__ == "__main__":
    unittest.main()
