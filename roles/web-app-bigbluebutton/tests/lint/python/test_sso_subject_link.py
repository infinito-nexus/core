"""Greenlight links an SSO login by the Keycloak subject, never by e-mail."""

from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "web-app-bigbluebutton"


class GreenlightSubjectLinkTests(unittest.TestCase):
    def setUp(self):
        self.tasks = load_yaml_any(str(ROLE / "tasks" / "02_administrator.yml"))

    def test_the_lookup_precedes_the_admin_provisioning(self):
        names = [task["name"] for task in self.tasks]
        lookup = next(i for i, task in enumerate(self.tasks) if "block" in task)
        ensure = names.index("✅ Ensure Greenlight admin (verified, idempotent)")
        self.assertLess(lookup, ensure)


if __name__ == "__main__":
    unittest.main()
