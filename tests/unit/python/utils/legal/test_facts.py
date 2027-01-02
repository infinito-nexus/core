# covers: roles/**
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import DOMAINS, applications
from utils.legal.facts import (
    ai_is_off,
    collect,
    declarations,
    direct_url,
    in_use,
    without_declaration,
)
from utils.legal.providers import choosing

DEPLOYED = ["web-app-gitea", "web-app-chat"]
NO_DAYS = (0, -1, 1.5, True, "", "soon", None, [30])


class TestCollect(unittest.TestCase):
    def setUp(self):
        self.facts = collect(applications(), DEPLOYED, DOMAINS, [])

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
            [],
        )
        self.assertIn("web-app-idle", facts["roles"])
        self.assertNotIn("web-app-idle", facts["sites"])

    def test_site_names_the_shared_services_it_uses(self):
        self.assertEqual(
            self.facts["shared"],
            {"web-app-chat": [], "web-app-gitea": ["web-app-keycloak"]},
        )

    def test_a_retention_holds_the_days_its_setting_has_now(self):
        for value, days in ((180, 180), (30, 30), ("90", 90)):
            with self.subTest(value=value):
                apps = applications()
                gitea = apps["web-app-gitea"]
                gitea["legal"]["processing"][1]["retention"] = {"days": "demo.kept"}
                gitea["services"]["demo"] = {"kept": value}
                roles = collect(apps, DEPLOYED, DOMAINS, [])["roles"]
                self.assertEqual(
                    [e["retention"] for e in roles["web-app-gitea"]["processing"]],
                    ["account", {"days": days}],
                )

    def test_a_retention_without_a_number_of_days_stops_the_pages(self):
        for services in ({}, {"demo": {}}, *({"demo": {"kept": v}} for v in NO_DAYS)):
            with self.subTest(services=services):
                apps = applications()
                gitea = apps["web-app-gitea"]
                gitea["legal"]["processing"][1]["retention"] = {"days": "demo.kept"}
                gitea["services"].update(services)
                with self.assertRaisesRegex(ValueError, "services.demo.kept"):
                    collect(apps, DEPLOYED, DOMAINS, [])

    def test_licences_come_from_license_meta(self):
        self.assertEqual(
            sorted(self.facts["licences"]), ["web-app-gitea", "web-app-keycloak"]
        )

    def test_a_deployed_role_without_a_declaration_is_named(self):
        apps = applications()
        self.assertEqual(without_declaration(apps, DEPLOYED), [])
        del apps["web-app-keycloak"]["legal"]
        del apps["web-app-idle"]["legal"]
        apps["web-app-foreign"] = {"services": {}}
        apps["svc-stack"] = {"services": {}}
        self.assertEqual(
            without_declaration(
                apps, [*DEPLOYED, "web-app-foreign", "svc-stack", "all"]
            ),
            ["web-app-foreign", "web-app-keycloak"],
        )

    def test_a_caller_that_does_not_say_who_is_listed_is_refused(self):
        apps = applications()
        for call in (
            lambda: in_use(apps["web-app-chat"]),
            lambda: declarations(apps, DEPLOYED),
            lambda: collect(apps, DEPLOYED, DOMAINS),
        ):
            self.assertRaises(TypeError, call)

    def test_disabled_service_does_not_pull_its_provider(self):
        apps = applications()
        apps["web-app-gitea"]["services"]["sso"]["enabled"] = False
        self.assertEqual(
            sorted(declarations(apps, ["web-app-gitea"], [])), ["web-app-gitea"]
        )


class TestAiThroughAService(unittest.TestCase):
    def _chat(self, enabled, listed):
        apps = applications()
        chat = apps["web-app-chat"]
        chat["legal"]["ai"]["service"] = "litellm"
        chat["legal"]["processing"] = [
            {"purpose": "ai", "recipients": "instance"},
            {"purpose": "content", "recipients": []},
        ]
        chat["services"]["litellm"] = {"enabled": enabled, "shared": enabled}
        return declarations(apps, ["web-app-chat"], listed)["web-app-chat"]

    def test_the_ai_drops_out_while_the_service_is_off(self):
        for enabled in (False, "False"):
            with self.subTest(enabled=enabled):
                chat = self._chat(enabled, [])
                self.assertEqual(
                    [entry["purpose"] for entry in chat["processing"]], ["content"]
                )
                self.assertFalse(chat["ai"]["interaction"] or chat["ai"]["synthetic"])
                self.assertEqual(choosing({"web-app-chat": chat}), [])

    def test_a_list_by_hand_keeps_the_ai_while_the_service_is_off(self):
        chat = self._chat(False, listed=["web-app-chat"])
        self.assertTrue(chat["ai"]["interaction"])
        self.assertEqual(choosing({"web-app-chat": chat}), ["web-app-chat"])
        other = self._chat(False, listed=["web-app-gitea"])
        self.assertFalse(other["ai"]["interaction"])

    def test_the_ai_stays_while_one_of_its_services_is_on(self):
        for gateway, panel, stays in (
            (True, False, True),
            (False, "True", True),
            (False, False, False),
        ):
            with self.subTest(gateway=gateway, panel=panel):
                apps = applications()
                chat = apps["web-app-chat"]
                chat["legal"]["ai"]["service"] = ["litellm", "panel"]
                chat["services"] = {
                    "litellm": {"enabled": gateway, "shared": False},
                    "panel": {"enabled": panel},
                }
                facts = declarations(apps, ["web-app-chat"], [])["web-app-chat"]["ai"]
                self.assertIs(facts["interaction"], stays)

    def test_the_ai_stays_while_the_role_takes_its_direct_way(self):
        for gateway, way, url, stays in (
            (False, "True", "https://api.acme.example/v1", True),
            (False, True, "https://api.acme.example/v1", True),
            (False, False, None, False),
            (True, True, None, True),
        ):
            with self.subTest(gateway=gateway, way=way):
                chat = applications()["web-app-chat"]
                chat["legal"]["ai"].update(service="litellm", direct="chat.bridge")
                chat["services"] = {
                    "litellm": {"enabled": gateway, "shared": False},
                    "chat": {
                        "bridge": {"enabled": way, "url": "https://api.acme.example/v1"}
                    },
                }
                self.assertEqual(direct_url(chat), url)
                self.assertIs(ai_is_off(chat), not stays)
                self.assertIs(in_use(chat, False)["ai"]["interaction"], stays)

    def test_the_ai_and_its_provider_are_declared_while_the_service_is_on(self):
        for enabled in (True, "True"):
            with self.subTest(enabled=enabled):
                chat = self._chat(enabled, [])
                self.assertTrue(chat["ai"]["interaction"])
                self.assertEqual(choosing({"web-app-chat": chat}), ["web-app-chat"])


if __name__ == "__main__":
    unittest.main()
