# covers: roles/**
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import applications
from utils.legal.facts import declarations
from utils.legal.pages.addresses import address

BASE = "https://html.example.org/"
DEPLOYED = ["web-svc-legal", "web-app-gitea"]


def _address(topic, deployed, statements):
    roles = declarations(applications(), deployed, [])
    return address(topic, BASE, deployed, roles, statements)


class TestAddress(unittest.TestCase):
    def test_page_address_under_the_html_root(self):
        self.assertEqual(
            _address("privacy", DEPLOYED, {}),
            "https://html.example.org/legal/privacy.html",
        )

    def test_empty_while_the_legal_role_is_not_deployed(self):
        self.assertEqual(_address("imprint", ["web-app-gitea"], {}), "")

    def test_ai_only_with_a_deployed_ai_role(self):
        self.assertEqual(_address("ai", DEPLOYED, {}), "")
        self.assertEqual(
            _address("ai", [*DEPLOYED, "web-app-chat"], {}),
            "https://html.example.org/legal/ai.html",
        )

    def test_report_only_with_published_user_content(self):
        self.assertEqual(
            _address("report", DEPLOYED, {}),
            "https://html.example.org/legal/imprint.html#dsa",
        )
        self.assertEqual(_address("report", ["web-svc-legal", "web-app-chat"], {}), "")

    def test_statement_page_only_when_supplied(self):
        self.assertEqual(_address("terms", DEPLOYED, {}), "")
        self.assertEqual(
            _address("terms", DEPLOYED, {"terms": "Be nice."}),
            "https://html.example.org/legal/terms.html",
        )

    def test_unknown_topic_fails(self):
        with self.assertRaisesRegex(ValueError, "faq"):
            _address("faq", DEPLOYED, {})


if __name__ == "__main__":
    unittest.main()
