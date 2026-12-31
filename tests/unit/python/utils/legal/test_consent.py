# covers: tests/unit/python/utils/legal/_fixtures.py utils/legal/consent.py
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import silent
from utils.legal.consent import consent_question, share_a_name, statistics_storage
from utils.legal.vocabulary import MEASURING_ROLE

UNMEASURED = {"before": "none", "after": "none"}


def _entry(name, category, kind):
    return {
        "name": name,
        "kind": kind,
        "purpose": "statistics",
        "category": category,
        "lifetime": "months_13",
        "party": "instance",
        "evidence": "x",
    }


def _role(*entries):
    return {**silent(), "storage": list(entries)}


class TestStatisticsStorage(unittest.TestCase):
    def test_declining_statistics_takes_the_entries_of_that_category_alone(self):
        tracker = _role(
            _entry("_pk_id.*", "statistics", "cookie"),
            _entry("MATOMO_SESSID", "essential", "cookie"),
            _entry("defaultViewId", "preferences", "cookie"),
            _entry("banner", "marketing", "cookie"),
        )
        other = _role(_entry("_pk_id.*", "statistics", "cookie"))
        self.assertEqual(
            statistics_storage({"a": tracker, "b": other})["cookie"], ["_pk_id.*"]
        )

    def test_the_keys_of_the_browser_storage_are_told_apart_by_kind(self):
        role = _role(
            _entry("device", "statistics", "local_storage"),
            _entry("visit", "statistics", "session_storage"),
            _entry("theme", "preferences", "local_storage"),
        )
        self.assertEqual(
            statistics_storage({"a": role}),
            {"cookie": [], "local_storage": ["device"], "session_storage": ["visit"]},
        )


class TestConsentQuestion(unittest.TestCase):
    def test_the_same_name_is_removed_only_at_the_site_that_does_not_need_it(self):
        roles = {
            "mail": _role(_entry("language", "preferences", "cookie")),
            "wiki": _role(_entry("language", "essential", "cookie")),
        }
        mail, wiki, both = (
            consent_question(roles, at_site, UNMEASURED)
            for at_site in (["mail"], ["wiki"], ["mail", "wiki"])
        )
        self.assertEqual(
            (mail["remove"]["cookie"], mail["keep"]["cookie"]), (["language"], [])
        )
        self.assertEqual(wiki["remove"]["cookie"], [])
        self.assertEqual(both["keep"]["cookie"], ["language"])

    def test_the_essential_names_a_removed_pattern_covers_are_kept_by_kind(self):
        role = _role(
            _entry("app_*", "preferences", "local_storage"),
            _entry("app_draft-*", "essential", "local_storage"),
            _entry("session", "essential", "local_storage"),
            _entry("app_token", "essential", "session_storage"),
        )
        self.assertEqual(
            consent_question({"app": role}, ["app"], UNMEASURED)["keep"],
            {"cookie": [], "local_storage": ["app_draft-*"], "session_storage": []},
        )

    def test_every_site_asks_about_what_some_role_of_the_instance_declares(self):
        silent_site = _role()
        for names, asked in (
            ({"statistics", "preferences"}, ["statistics", "preferences"]),
            ({"preferences"}, ["preferences"]),
            ({"essential"}, []),
        ):
            with self.subTest(names=names):
                other = _role(*(_entry(name, name, "cookie") for name in names))
                roles = {"site": silent_site, "other": other}
                question = consent_question(roles, ["site"], UNMEASURED)
                self.assertEqual(question["ask"], asked)

    def test_a_measurement_consent_does_not_change_is_no_question(self):
        matomo = _role(
            _entry("_pk_id.*", "statistics", "cookie"),
            _entry("feedback-question", "preferences", "cookie"),
        )
        counting = _role(_entry("visitor", "statistics", "cookie"))
        for before, after, others, asked in (
            ("none", "none", {}, ["preferences"]),
            ("anonymous", "anonymous", {}, ["preferences"]),
            ("none", "anonymous", {}, ["statistics", "preferences"]),
            ("anonymous", "full", {}, ["statistics", "preferences"]),
            ("none", "none", {"app": counting}, ["statistics", "preferences"]),
        ):
            with self.subTest(before=before, after=after, others=list(others)):
                roles = {MEASURING_ROLE: matomo, **others}
                levels = {"before": before, "after": after}
                self.assertEqual(consent_question(roles, [], levels)["ask"], asked)


class TestShareAName(unittest.TestCase):
    def test_two_patterns_share_a_name_when_one_key_matches_both(self):
        for one, other, shared in (
            ("theme", "theme", True),
            ("theme", "them", False),
            ("recent*", "recent", True),
            ("recent*", "*-draft", True),
            ("a*c", "ab*", True),
            ("a*c", "b*", False),
            ("*", "anything", True),
            ("a?c", "abc", False),
        ):
            with self.subTest(one=one, other=other):
                self.assertIs(share_a_name(one, other), shared)
                self.assertIs(share_a_name(other, one), shared)


if __name__ == "__main__":
    unittest.main()
