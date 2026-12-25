# covers: roles/**
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import DOMAINS, applications
from utils.legal.facts import collect, declarations
from utils.legal.providers import undeclared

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

    def test_a_role_without_a_web_face_is_no_site_despite_its_domain(self):
        facts = collect(
            applications(),
            [*DEPLOYED, "web-app-idle"],
            {**DOMAINS, "web-app-idle": "idle.example.org"},
        )
        self.assertIn("web-app-idle", facts["roles"])
        self.assertNotIn("web-app-idle", facts["sites"])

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


class TestAiThroughAService(unittest.TestCase):
    def _chat(self, enabled):
        apps = applications()
        chat = apps["web-app-chat"]
        chat["legal"]["ai"]["service"] = "litellm"
        chat["legal"]["processing"] = [
            {"purpose": "ai", "recipients": "instance"},
            {"purpose": "content", "recipients": []},
        ]
        chat["services"]["litellm"] = {"enabled": enabled, "shared": enabled}
        return declarations(apps, ["web-app-chat"])["web-app-chat"]

    def test_the_ai_drops_out_while_the_service_is_off(self):
        for enabled in (False, "False"):
            with self.subTest(enabled=enabled):
                chat = self._chat(enabled)
                self.assertEqual(
                    [entry["purpose"] for entry in chat["processing"]], ["content"]
                )
                self.assertFalse(chat["ai"]["interaction"] or chat["ai"]["synthetic"])
                self.assertEqual(undeclared({"web-app-chat": chat}, {}), [])

    def test_the_ai_and_its_provider_are_declared_while_the_service_is_on(self):
        for enabled in (True, "True"):
            with self.subTest(enabled=enabled):
                chat = self._chat(enabled)
                self.assertTrue(chat["ai"]["interaction"])
                self.assertEqual(
                    undeclared({"web-app-chat": chat}, {}),
                    ["service_provider.legal.providers.web-app-chat"],
                )


if __name__ == "__main__":
    unittest.main()
