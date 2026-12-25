# covers: roles/**
from __future__ import annotations

import copy
import unittest

from tests.unit.python.utils.legal._fixtures import (
    DOMAINS,
    INSTANCE,
    VOCABULARY,
    applications,
)
from utils.legal.facts import collect
from utils.legal.pages.build import build_pages

STATISTICS = {"before_consent": "none", "after_consent": "full"}
DEPLOYED = ["web-app-gitea", "web-app-chat"]


def _pages(deployed, instance, statistics):
    facts = collect(applications(), list(deployed), DOMAINS)
    return build_pages(facts, instance, statistics, VOCABULARY["eea"])


def _standard():
    return _pages(DEPLOYED, copy.deepcopy(INSTANCE), None)


def _section(page, anchor):
    return next(part for part in page["sections"] if part["id"] == anchor)


def _anchors(page):
    return [part["id"] for part in page["sections"]]


def _rows(part):
    return next(block["table"]["rows"] for block in part["blocks"] if "table" in block)


class TestPageSet(unittest.TestCase):
    def test_one_page_per_topic_with_facts(self):
        self.assertEqual(
            list(_standard()), ["imprint", "privacy", "cookies", "ai", "licences"]
        )

    def test_ai_page_left_out_without_ai_role(self):
        pages = _pages(["web-app-gitea"], copy.deepcopy(INSTANCE), None)
        self.assertNotIn("ai", pages)

    def test_supplied_statement_adds_its_page(self):
        instance = copy.deepcopy(INSTANCE)
        instance["legal"]["statements"]["terms"] = "First part.\n\nSecond part."
        page = _pages(DEPLOYED, instance, None)["terms"]
        self.assertEqual(
            page["sections"][0]["blocks"], [{"text": ["First part.", "Second part."]}]
        )


class TestImprint(unittest.TestCase):
    def test_parts_without_facts_are_left_out(self):
        anchors = _anchors(_standard()["imprint"])
        self.assertIn("vat_id", anchors)
        self.assertNotIn("register", anchors)
        self.assertNotIn("professional_rules", anchors)

    def test_dsa_contact_points_appear_with_user_content(self):
        self.assertIn("dsa", _anchors(_standard()["imprint"]))
        chat_only = _pages(["web-app-chat"], copy.deepcopy(INSTANCE), None)
        self.assertNotIn("dsa", _anchors(chat_only["imprint"]))

    def test_an_empty_dsa_contact_is_the_contact_address_of_the_provider(self):
        instance = copy.deepcopy(INSTANCE)
        instance["legal"]["dsa_contact"] = ""
        part = _section(_pages(DEPLOYED, instance, None)["imprint"], "dsa")
        self.assertIn(instance["contact"]["email"], str(part["blocks"]))

    def test_no_contact_address_at_all_fails_naming_the_key(self):
        instance = copy.deepcopy(INSTANCE)
        instance["legal"]["dsa_contact"] = ""
        instance["contact"]["email"] = ""
        with self.assertRaisesRegex(ValueError, "service_provider.legal.dsa_contact"):
            _pages(DEPLOYED, instance, None)

    def test_missing_instance_key_fails_naming_it(self):
        instance = copy.deepcopy(INSTANCE)
        del instance["legal"]["vat_id"]
        with self.assertRaisesRegex(KeyError, "service_provider.legal.vat_id"):
            _pages(DEPLOYED, instance, None)


class TestPrivacy(unittest.TestCase):
    def test_site_section_holds_the_shared_sign_in(self):
        rows = _rows(_section(_standard()["privacy"], "git.example.org"))
        self.assertEqual(
            [row[-1] for row in rows],
            ["web-app-gitea", "web-app-gitea", "web-app-keycloak"],
        )

    def test_site_without_processing_says_so(self):
        part = _section(_standard()["privacy"], "chat.example.org")
        self.assertEqual(part["blocks"], [{"p": "privacy_site_none", "args": {}}])

    def test_summary_lists_transfers_outside_the_eea_only(self):
        blocks = _section(_standard()["privacy"], "instance")["blocks"]
        tables = [block["table"]["rows"] for block in blocks if "table" in block]
        recipients, transfers = tables
        self.assertEqual(
            [row[0] for row in recipients],
            ["Host GmbH", "Mirror host", "secure.gravatar.com"],
        )
        self.assertEqual(
            [row[0] for row in transfers], ["Mirror host", "secure.gravatar.com"]
        )

    def test_statistics_levels_appear_only_with_matomo(self):
        self.assertNotIn("statistics", _anchors(_standard()["privacy"]))
        with_matomo = _pages(DEPLOYED, copy.deepcopy(INSTANCE), STATISTICS)
        part = _section(with_matomo["privacy"], "statistics")
        self.assertEqual(
            part["blocks"][0]["args"],
            {"before": {"term": "level_none"}, "after": {"term": "level_full"}},
        )

    def test_officer_appears_when_set(self):
        self.assertNotIn("officer", _anchors(_standard()["privacy"]))
        instance = copy.deepcopy(INSTANCE)
        instance["legal"]["officer"] = {
            "name": "Max Officer",
            "email": "dpo@example.org",
            "address": "Road 2\n12345 Town",
        }
        part = _section(_pages(DEPLOYED, instance, None)["privacy"], "officer")
        self.assertEqual(
            part["blocks"][0], {"lines": ["Max Officer", "Road 2", "12345 Town"]}
        )


class TestCookiesAndLicences(unittest.TestCase):
    def test_whole_table_and_one_per_site_that_sets_anything(self):
        page = _standard()["cookies"]
        self.assertEqual(
            [row[0] for row in _rows(_section(page, "all"))],
            ["i_like_gitea", "KEYCLOAK_SESSION"],
        )
        self.assertIn("git.example.org", _anchors(page))
        self.assertNotIn("chat.example.org", _anchors(page))

    def test_licence_rows_come_from_license_meta(self):
        rows = _rows(_section(_standard()["licences"], "roles"))
        self.assertEqual(
            rows,
            [
                ["web-app-gitea", "MIT", "https://gitea.com/license"],
                ["web-app-keycloak", "Apache-2.0", "https://keycloak.org/license"],
            ],
        )


if __name__ == "__main__":
    unittest.main()
