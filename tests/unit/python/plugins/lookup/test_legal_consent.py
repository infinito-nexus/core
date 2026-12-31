# covers: ansible.cfg plugins/lookup/legal_consent.py roles/sys-front-inj-legal/vars/main.yml utils/legal/** utils/roles/applications/services/registry.py
from __future__ import annotations

import unittest
from typing import Any

from tests.unit.python.plugins.lookup._script_settings import script_settings
from tests.unit.python.utils.legal._fixtures import applications

SITE = "web-app-gitea"
SIGN_IN = "web-app-keycloak"
OTHER = "web-app-chat"


def _asked(application_id: str, deployed: list[str]) -> dict[str, Any]:
    """
    Args:
        application_id: the role whose site gets the script.
        deployed: the roles of the host.

    Returns:
        What the settings of the site say about the question to the visitor,
        while each role remembers one search and the site needs its language.
    """
    tree = applications()
    for role, entries in (
        (SITE, [("git_*", "preferences"), ("git_language", "essential")]),
        (SIGN_IN, [("login_*", "preferences")]),
        (OTHER, [("chat_*", "preferences"), ("chat_visit", "statistics")]),
    ):
        tree[role]["legal"]["storage"] = [
            {"name": name, "kind": "local_storage", "category": category}
            for name, category in entries
        ]
    tree["web-app-foreign"] = {"services": {}}
    variables = {
        "application_id": application_id,
        "group_names": deployed,
        "INJ_LEGAL_STATISTICS": {"before": "none", "after": "none"},
    }
    return script_settings(("consent",), tree, variables)["consent"]


class TestLegalConsent(unittest.TestCase):
    def test_a_site_removes_what_itself_and_its_shared_services_remember(self) -> None:
        asked = _asked(SITE, [SITE, OTHER])
        self.assertEqual(asked["remove"]["local_storage"], ["git_*", "login_*"])
        self.assertEqual(asked["keep"]["local_storage"], ["git_language"])
        self.assertEqual(asked["ask"], ["statistics", "preferences"])

    def test_the_question_names_no_category_the_host_does_not_use(self) -> None:
        self.assertEqual(_asked(SITE, [SITE])["ask"], ["preferences"])

    def test_a_site_without_a_declaration_asks_and_removes_nothing(self) -> None:
        asked = _asked("web-app-foreign", [SITE, "web-app-foreign"])
        self.assertEqual(asked["ask"], ["preferences"])
        self.assertEqual(asked["remove"]["local_storage"], [])


if __name__ == "__main__":
    unittest.main()
