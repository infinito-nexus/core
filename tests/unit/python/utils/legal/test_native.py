# covers: roles/**
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import DOMAINS, applications, silent
from utils.legal.native import (
    ENTRY_TOPICS,
    entry_links,
    link_texts,
    redirects,
    unlinked_sites,
)

LEGAL = {
    "imprint": "https://html.example.org/legal/imprint.html",
    "privacy": "https://html.example.org/legal/privacy.html",
    "cookies": "https://html.example.org/legal/cookies.html",
    "ai": "",
}
REDIRECT = {
    "route": "redirect",
    "paths": {"privacy": "/privacy.html", "imprint": "/imprint.html", "ai": "/ai"},
}

NO_ENTRY = {"route": "none", "reason": "x"}


def _with_route_none(menu=None):
    apps = applications()
    apps["web-app-chat"]["legal"]["native_entry"] = NO_ENTRY
    if menu is not None:
        apps["web-app-chat"]["services"]["menu"] = {"enabled": menu}
    return apps


class TestEntryLinks(unittest.TestCase):
    def test_privacy_points_at_the_section_of_the_site(self):
        self.assertEqual(
            entry_links(LEGAL, "chat.example.org"),
            [
                {"topic": "imprint", "url": LEGAL["imprint"]},
                {"topic": "privacy", "url": LEGAL["privacy"] + "#chat.example.org"},
                {"topic": "cookies", "url": LEGAL["cookies"]},
            ],
        )

    def test_empty_while_the_legal_role_is_not_deployed(self):
        self.assertEqual(
            entry_links({"imprint": "", "privacy": ""}, "x.example.org"), []
        )


class TestRedirects(unittest.TestCase):
    def test_each_declared_address_with_a_page_redirects_sorted_by_path(self):
        self.assertEqual(
            redirects(REDIRECT, LEGAL, "fixture.example.org"),
            [
                {"path": "/imprint.html", "url": LEGAL["imprint"]},
                {
                    "path": "/privacy.html",
                    "url": LEGAL["privacy"] + "#fixture.example.org",
                },
            ],
        )

    def test_other_routes_and_missing_entries_redirect_nothing(self):
        for native_entry in ({"route": "setting"}, {}, None, "redirect"):
            with self.subTest(native_entry=native_entry):
                self.assertEqual(redirects(native_entry, LEGAL, "x.example.org"), [])

    def test_nothing_while_the_legal_role_is_not_deployed(self):
        self.assertEqual(redirects(REDIRECT, {}, "x.example.org"), [])


class TestLinkTexts(unittest.TestCase):
    def test_every_link_carries_the_label_of_its_page(self):
        labels = {f"legal_{topic}": topic.upper() for topic in ENTRY_TOPICS}
        links = entry_links(LEGAL, "x.example.org")
        self.assertEqual(
            link_texts(links, labels),
            [{"url": item["url"], "text": item["topic"].upper()} for item in links],
        )


class TestUnlinkedSites(unittest.TestCase):
    DEPLOYED = ("web-svc-legal", "web-app-gitea", "web-app-chat")

    def test_sites_with_a_native_entry_pass(self):
        self.assertEqual(unlinked_sites(applications(), self.DEPLOYED, DOMAINS), [])

    def test_route_none_without_the_bar_is_named_with_its_domain(self):
        for menu in (None, False, "False"):
            with self.subTest(menu=menu):
                self.assertEqual(
                    unlinked_sites(_with_route_none(menu), self.DEPLOYED, DOMAINS),
                    ["web-app-chat (chat.example.org)"],
                )

    def test_route_none_with_the_bar_passes(self):
        for menu in (True, "True"):
            with self.subTest(menu=menu):
                self.assertEqual(
                    unlinked_sites(_with_route_none(menu), self.DEPLOYED, DOMAINS), []
                )

    def test_a_role_that_cannot_carry_the_bar_is_not_checked(self):
        apps = applications()
        for role, legal in (
            ("svc-db-fixture", silent()),
            ("svc-prx-fixture", {**silent(), "native_entry": NO_ENTRY}),
            ("web-svc-fixture", silent()),
        ):
            with self.subTest(role=role):
                self.assertEqual(
                    unlinked_sites(
                        {**apps, role: {"legal": legal, "services": {}}},
                        [*self.DEPLOYED, role],
                        {**DOMAINS, role: "fixture.example.org"},
                    ),
                    [],
                )

    def test_undeployed_site_is_not_checked(self):
        self.assertEqual(
            unlinked_sites(
                _with_route_none(), ["web-svc-legal", "web-app-gitea"], DOMAINS
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
