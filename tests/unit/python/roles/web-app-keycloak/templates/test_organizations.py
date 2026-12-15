from __future__ import annotations

import unittest

from .test_realm_import_json import ROLE_SERVICES


class TestOrganizationsSwitch(unittest.TestCase):
    def test_services_declare_the_switch_off(self) -> None:
        self.assertIs(ROLE_SERVICES["keycloak"]["organizations"]["enabled"], False)


if __name__ == "__main__":
    unittest.main()
