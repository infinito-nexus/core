# covers: roles/web-app-discourse/vars/main.yml roles/web-app-discourse/meta/legal.yml plugins/filter/legal_native.py
from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.template import Templar

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.legal.native import redirects
from utils.roles.mapping import ROLE_FILE_META_LEGAL, ROLE_FILE_VARS_MAIN

filter_loader.add_directory(str(PROJECT_ROOT / "plugins" / "filter"))

ROLE = PROJECT_ROOT / "roles" / "web-app-discourse"
SITE = "forum.example.org"
PAGES = {
    "imprint": "https://html.example.org/legal/imprint.html",
    "privacy": "https://html.example.org/legal/privacy.html",
}
ENTRY = load_yaml_any(str(ROLE / ROLE_FILE_META_LEGAL))["native_entry"]


def _settings(legal: dict[str, str]) -> dict[str, dict[str, Any]]:
    """
    Args:
        legal: the page addresses, ``service_provider.legal``.

    Returns:
        ``DISCOURSE_LEGAL_SETTINGS`` as the deploy hands it to Discourse.
    """
    role_vars = DataLoader().load_from_file(
        str(ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
    )
    answers = {"config": ENTRY, "domain": SITE}

    def get(name, *_args, **_kwargs):
        return mock.Mock(run=lambda terms, variables, **kwargs: [answers[name]])

    variables = {**role_vars, "service_provider": {"legal": legal}}
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        return Templar(loader=DataLoader(), variables=variables).template(
            role_vars["DISCOURSE_LEGAL_SETTINGS"]
        )


class TestDiscourseLinksTheGeneratedPages(unittest.TestCase):
    def test_each_setting_names_an_address_the_proxy_sends_to_its_page(self) -> None:
        sent = {item["path"]: item["url"] for item in redirects(ENTRY, PAGES, SITE)}
        settings = _settings(PAGES)
        for setting, page in (
            ("tos_url", PAGES["imprint"]),
            ("privacy_policy_url", f"{PAGES['privacy']}#{SITE}"),
        ):
            with self.subTest(setting=setting):
                self.assertTrue(settings[setting]["served"])
                self.assertEqual(page, sent[settings[setting]["path"]])

    def test_no_setting_counts_as_served_without_the_legal_role(self) -> None:
        self.assertEqual(
            [False, False], [setting["served"] for setting in _settings({}).values()]
        )


if __name__ == "__main__":
    unittest.main()
