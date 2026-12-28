# covers: ansible.cfg
"""Unit tests for ``utils/roles/applications/dashboard.py``."""

from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from utils.roles.applications.dashboard import (
    card_is_displayed,
    card_target_key,
    link_fits_frame,
)

ONION = "a" * 56 + ".onion"
CLEAR_PAGE = "dashboard.example.com"
ONION_PAGE = f"dashboard.{ONION}"
ROLE = "web-app-listmonk"
NEWSLETTER = "https://newsletter.example.com/subscription/form"
ONION_NEWSLETTER = f"http://newsletter.{ONION}/subscription/form"


class TestCardTargetKey(unittest.TestCase):
    def test_a_binding_without_the_key_targets_the_primary_domain(self):
        self.assertEqual(
            "", card_target_key("web-app-foo", {"enabled": True, "shared": True})
        )

    def test_a_missing_binding_targets_the_primary_domain(self):
        self.assertEqual("", card_target_key("web-app-foo", None))

    def test_the_named_key_is_returned(self):
        self.assertEqual(
            "element",
            card_target_key("web-app-matrix", {"card": "element"}),
        )

    def test_surrounding_whitespace_is_dropped(self):
        self.assertEqual(
            "webmail",
            card_target_key("web-app-stalwart", {"card": " webmail "}),
        )

    def test_an_alias_canonical_key_is_not_a_card_target(self):
        self.assertEqual("", card_target_key("web-svc-cdn", {"canonical": "cdn"}))

    def test_an_empty_key_fails_loudly(self):
        with self.assertRaisesRegex(AnsibleError, "web-app-foo"):
            card_target_key("web-app-foo", {"card": "  "})

    def test_a_non_string_key_fails_loudly(self):
        with self.assertRaises(AnsibleError):
            card_target_key("web-app-foo", {"card": ["element"]})


class TestCardIsDisplayed(unittest.TestCase):
    def test_a_binding_without_the_key_is_displayed(self):
        self.assertTrue(card_is_displayed("web-app-foo", {"shared": True}))

    def test_a_missing_binding_is_displayed(self):
        self.assertTrue(card_is_displayed("web-app-foo", None))

    def test_enabled_false_hides_the_card(self):
        self.assertFalse(card_is_displayed("web-app-foo", {"enabled": False}))

    def test_enabled_true_shows_the_card(self):
        self.assertTrue(card_is_displayed("web-app-foo", {"enabled": True}))

    def test_a_rendered_string_flag_is_read_as_a_boolean(self):
        self.assertFalse(card_is_displayed("web-app-foo", {"enabled": "False"}))

    def test_a_non_boolean_flag_fails_loudly(self):
        with self.assertRaisesRegex(AnsibleError, "web-app-foo"):
            card_is_displayed("web-app-foo", {"enabled": "maybe"})


class _Lookups:
    """
    Args:
        enabled: what the ``config`` lookup reads for the dashboard service.
        handover: what the ``network_handover`` lookup answers.
    """

    def __init__(self, enabled: object, handover: bool) -> None:
        self.answers = {"config": enabled, "network_handover": handover}

    def get(self, name: str, **_options: object) -> mock.Mock:
        return mock.Mock(run=mock.Mock(return_value=[self.answers[name]]))


class TestLinkFitsFrame(unittest.TestCase):
    def _frame(self, page: str, url: str, groups: list[str], lookups: _Lookups) -> bool:
        with mock.patch("utils.roles.applications.dashboard.lookup_loader", lookups):
            return link_fits_frame(
                ROLE,
                url,
                {"domain": page, "group_names": groups},
                loader=None,
                templar=mock.Mock(template=lambda value: value),
            )

    def test_a_link_of_the_network_of_the_page_opens_in_the_frame(self) -> None:
        for page, url in ((CLEAR_PAGE, NEWSLETTER), (ONION_PAGE, ONION_NEWSLETTER)):
            for enabled in (True, "True"):
                with self.subTest(page=page, enabled=enabled):
                    lookups = _Lookups(enabled, False)
                    self.assertTrue(self._frame(page, url, [ROLE], lookups))

    def test_a_link_the_page_would_refuse_opens_outside(self) -> None:
        for url, handover in ((NEWSLETTER, False), (ONION_NEWSLETTER, True)):
            with self.subTest(url=url):
                lookups = _Lookups(True, handover)
                self.assertFalse(self._frame(ONION_PAGE, url, [ROLE], lookups))

    def test_a_role_without_a_dashboard_service_has_no_frame(self) -> None:
        for groups, enabled in (([ROLE], False), ([ROLE], "False"), ([], True)):
            with self.subTest(groups=groups, enabled=enabled):
                lookups = _Lookups(enabled, False)
                self.assertFalse(self._frame(CLEAR_PAGE, NEWSLETTER, groups, lookups))


if __name__ == "__main__":
    unittest.main()
