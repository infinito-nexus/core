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
from utils.legal.pages.blocks import link
from utils.legal.pages.build import build_pages

STATISTICS = {"before_consent": "none", "after_consent": "full"}
DEPLOYED = ["web-app-gitea", "web-app-chat"]
ACME = {"name": "Acme Ltd.", "country": "FR"}


def _built(facts, instance, statistics, *, popup):
    return build_pages(facts, instance, statistics, VOCABULARY["eea"], popup=popup)


def _pages(deployed, instance, statistics):
    facts = collect(applications(), list(deployed), DOMAINS, [])
    return _built(facts, instance, statistics, popup=True)


def _standard():
    return _pages(DEPLOYED, copy.deepcopy(INSTANCE), None)


def _section(page, anchor):
    return next(part for part in page["sections"] if part["id"] == anchor)


def _anchors(page):
    return [part["id"] for part in page["sections"]]


def _rows(part):
    return next(block["table"]["rows"] for block in part["blocks"] if "table" in block)


def _short(page):
    return [line["p"] for line in page["short"]]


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

    def _ai_cells(self, models, recipients):
        apps = applications()
        chat = apps["web-app-chat"]["legal"]
        chat["ai"]["models"] = models
        chat["processing"] = [
            {
                "purpose": purpose,
                "data": ["content"],
                "basis": "contract",
                "retention": "account",
                "recipients": found,
            }
            for purpose, found in (("ai", recipients), ("content", []))
        ]
        facts = collect(apps, ["web-app-chat"], DOMAINS, [])
        pages = _built(facts, copy.deepcopy(INSTANCE), None, popup=True)
        return [row[4] for row in _rows(_section(pages["privacy"], "chat.example.org"))]

    def test_ai_on_the_instance_says_that_no_provider_receives_anything(self):
        self.assertEqual(
            self._ai_cells("instance", []),
            [{"term": "recipient_models_instance"}, ""],
        )

    def test_a_service_without_a_model_never_says_where_the_models_run(self):
        self.assertEqual(self._ai_cells("none", []), ["", ""])

    def test_a_named_ai_provider_takes_the_place_of_that_statement(self):
        provider = {"name": "Nord AS", "country": "NO"}
        self.assertEqual(self._ai_cells("provider", [provider]), ["Nord AS", ""])

    def test_names_that_hold_a_comma_stay_apart(self):
        providers = [
            {"name": "Nord, AS", "country": "NO"},
            {"name": "Sud, SA", "country": "FR"},
        ]
        self.assertEqual(
            self._ai_cells("provider", providers), ["Nord, AS; Sud, SA", ""]
        )

    def test_ai_at_an_unnamed_provider_never_claims_to_stay_on_the_instance(self):
        self.assertEqual(self._ai_cells("provider", []), ["", ""])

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

    def test_the_short_version_follows_whether_data_leaves_the_eea(self):
        self.assertIn("privacy_transfers_some", _short(_standard()["privacy"]))
        instance = copy.deepcopy(INSTANCE)
        instance["legal"]["processors"] = []
        inside = _pages(["web-app-chat"], instance, None)["privacy"]
        self.assertIn("privacy_no_transfers", _short(inside))

    def test_the_short_version_counts_a_recipient_that_sends_data_on(self):
        apps = applications()
        apps["web-app-chat"]["legal"]["processing"] = [
            {
                "purpose": "ai",
                "data": ["content"],
                "basis": "contract",
                "retention": "account",
                "recipients": [
                    {
                        **ACME,
                        "onward": {"country": "US", "safeguard": "standard_clauses"},
                    }
                ],
            }
        ]
        facts = collect(apps, ["web-app-chat"], DOMAINS, [])
        page = _built(facts, copy.deepcopy(INSTANCE), None, popup=True)["privacy"]
        self.assertIn("privacy_transfers_some", _short(page))

    def test_a_list_is_announced_only_when_it_has_entries(self):
        pages = _pages(["web-app-chat"], copy.deepcopy(INSTANCE), None)
        said = [
            block["p"]
            for part in pages["privacy"]["sections"]
            for block in part["blocks"]
            if "p" in block
        ]
        self.assertIn("privacy_no_transfers", said)
        self.assertNotIn("privacy_transfers", said)

    def test_a_recipient_in_the_eea_that_sends_data_on_is_a_transfer(self):
        apps = applications()
        gitea = apps["web-app-gitea"]["legal"]
        onward = {"country": "US", "safeguard": "standard_clauses"}
        gitea["processing"] = [
            {**entry, "recipients": [{**ACME, "onward": onward}]}
            for entry in gitea["processing"]
        ]
        facts = collect(apps, ["web-app-gitea"], DOMAINS, [])
        page = _built(facts, copy.deepcopy(INSTANCE), None, popup=True)["privacy"]
        blocks = _section(page, "instance")["blocks"]
        recipients, transfers = (b["table"]["rows"] for b in blocks if "table" in b)
        self.assertIn([ACME["name"], "FR", ""], [[r[0], *r[2:4]] for r in recipients])
        self.assertEqual(
            [[row[0], *row[2:4]] for row in transfers if row[0] == ACME["name"]],
            [[ACME["name"], "US", {"term": "safeguard_standard_clauses"}]] * 2,
        )
        said = [
            block["args"]
            for block in _section(page, "git.example.org")["blocks"]
            if block.get("p") == "privacy_site_onward"
        ]
        self.assertEqual(
            said,
            [
                {
                    "name": ACME["name"],
                    "country": {"country": "US"},
                    "safeguard": {"term": "safeguard_standard_clauses"},
                }
            ],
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

    def test_the_short_version_says_when_statistics_run_before_the_choice(self):
        for before, said in (("none", False), ("anonymous", True), ("full", True)):
            with self.subTest(before=before):
                levels = {**STATISTICS, "before_consent": before}
                page = _pages(DEPLOYED, copy.deepcopy(INSTANCE), levels)["cookies"]
                self.assertEqual("cookies_short_measured" in _short(page), said)
        self.assertNotIn("cookies_short_measured", _short(_standard()["cookies"]))

    def test_the_page_says_what_happens_unasked_only_without_the_window(self):
        facts = collect(applications(), DEPLOYED, DOMAINS, [])
        asked, unasked = (
            _section(pages["cookies"], "about")["blocks"]
            for pages in (
                _built(facts, copy.deepcopy(INSTANCE), None, popup=popup)
                for popup in (True, False)
            )
        )
        self.assertEqual(
            [block["p"] for block in unasked if block not in asked], ["cookies_unasked"]
        )

    def test_licence_rows_come_from_license_meta(self):
        rows = _rows(_section(_standard()["licences"], "roles"))
        self.assertEqual(
            rows,
            [
                ["web-app-gitea", link("https://gitea.com/license", "MIT")],
                [
                    "web-app-keycloak",
                    link("https://keycloak.org/license", "Apache-2.0"),
                ],
            ],
        )


if __name__ == "__main__":
    unittest.main()
