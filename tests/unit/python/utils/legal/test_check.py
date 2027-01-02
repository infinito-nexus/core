# covers: roles/**
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import (
    DOMAINS,
    VOCABULARY,
    applications,
    silent,
)
from utils.legal.check import spec_facts
from utils.legal.facts import collect

LEGAL = {
    "imprint": "https://html.example.org/legal/imprint.html",
    "privacy": "https://html.example.org/legal/privacy.html",
    "cookies": "",
}


def _apps_with_legal_role():
    apps = applications()
    legal_role = silent()
    legal_role["storage"] = [
        {
            "name": "infinito_consent",
            "kind": "cookie",
            "purpose": "consent",
            "category": "essential",
            "lifetime": "years_1",
            "party": "instance",
            "evidence": "consent.js",
        }
    ]
    apps["web-svc-legal"] = {"legal": legal_role, "services": {}}
    return apps


def _facts(application_id, deployed):
    host = collect(_apps_with_legal_role(), deployed, DOMAINS, [])
    return spec_facts(host, application_id, LEGAL, VOCABULARY)


class TestSpecFacts(unittest.TestCase):
    def test_storage_joins_role_shared_services_and_legal_role(self):
        facts = _facts("web-app-gitea", ["web-svc-legal", "web-app-gitea"])
        self.assertEqual(
            [(item["role"], item["name"]) for item in facts["storage"]],
            [
                ("web-app-gitea", "i_like_gitea"),
                ("web-app-keycloak", "KEYCLOAK_SESSION"),
                ("web-svc-legal", "infinito_consent"),
            ],
        )
        self.assertEqual(facts["consent"], ["statistics"])

    def test_native_entry_and_generated_pages_of_the_site(self):
        facts = _facts("web-app-gitea", ["web-svc-legal", "web-app-gitea"])
        self.assertEqual(facts["route"], "selector")
        self.assertEqual(facts["selector"], "footer .right-links")
        self.assertEqual(
            facts["entries"],
            [
                {"topic": "imprint", "url": LEGAL["imprint"]},
                {"topic": "privacy", "url": LEGAL["privacy"] + "#git.example.org"},
            ],
        )

    def test_without_the_legal_role_only_role_and_shared_storage_count(self):
        facts = _facts("web-app-gitea", ["web-app-gitea"])
        self.assertNotIn("web-svc-legal", {item["role"] for item in facts["storage"]})

    def test_role_absent_from_the_host_checks_nothing(self):
        facts = _facts("web-app-chat", ["web-svc-legal", "web-app-gitea"])
        self.assertEqual(
            (facts["route"], facts["entries"], facts["storage"]), ("none", [], [])
        )


if __name__ == "__main__":
    unittest.main()
