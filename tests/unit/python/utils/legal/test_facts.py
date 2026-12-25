# covers: roles/**
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import DOMAINS, applications
from utils.legal.facts import collect, declarations

DEPLOYED = ["web-app-gitea", "web-app-chat"]


class TestCollect(unittest.TestCase):
    def setUp(self):
        self.facts = collect(applications(), DEPLOYED, DOMAINS)

    def test_shared_provider_counts_as_deployed(self):
        self.assertEqual(
            sorted(self.facts["roles"]),
            ["web-app-chat", "web-app-gitea", "web-app-keycloak"],
        )

    def test_undeployed_role_is_left_out(self):
        self.assertNotIn("web-app-idle", self.facts["roles"])

    def test_sites_are_the_listed_roles_with_a_domain(self):
        self.assertEqual(
            self.facts["sites"],
            {"web-app-chat": "chat.example.org", "web-app-gitea": "git.example.org"},
        )

    def test_site_names_the_shared_services_it_uses(self):
        self.assertEqual(
            self.facts["shared"],
            {"web-app-chat": [], "web-app-gitea": ["web-app-keycloak"]},
        )

    def test_licences_come_from_license_meta(self):
        self.assertEqual(
            sorted(self.facts["licences"]), ["web-app-gitea", "web-app-keycloak"]
        )

    def test_disabled_service_does_not_pull_its_provider(self):
        apps = applications()
        apps["web-app-gitea"]["services"]["sso"]["enabled"] = False
        self.assertEqual(
            sorted(declarations(apps, ["web-app-gitea"])), ["web-app-gitea"]
        )


if __name__ == "__main__":
    unittest.main()
