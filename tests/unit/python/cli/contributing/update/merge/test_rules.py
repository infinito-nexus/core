# covers: cli/contributing/update/merge/rules.py
from __future__ import annotations

import json
import unittest

from cli.contributing.update.merge.rules import Rule, RulesError, matching, parsed

UPDATER = "infinito-nexus-updater[bot]"
PATCH_LABELS = ("⬆️ update", "🟢 patch")


def pr(author, labels):
    return {"user": {"login": author}, "labels": [{"name": name} for name in labels]}


class TestParsed(unittest.TestCase):
    def test_empty_or_blank_declares_no_rule(self):
        self.assertEqual((parsed(""), parsed("  \n")), ((), ()))

    def test_a_rule_per_entry_in_order(self):
        text = json.dumps(
            [
                {"author": UPDATER, "labels": ["🟢 patch"]},
                {"author": "dependabot[bot]", "labels": ["⬆️ update", "🟡 minor"]},
            ]
        )
        self.assertEqual(
            parsed(text),
            (
                Rule(UPDATER, frozenset({"🟢 patch"})),
                Rule("dependabot[bot]", frozenset({"⬆️ update", "🟡 minor"})),
            ),
        )

    def test_an_unhashable_author_is_refused_as_rules_error(self):
        for author in ([UPDATER], {"login": UPDATER}):
            text = json.dumps([{"author": author, "labels": ["🟢 patch"]}])
            with self.subTest(author=author), self.assertRaises(RulesError):
                parsed(text)

    def test_invalid_values_are_refused(self):
        for text in (
            "not json",
            '{"author": "x"}',
            "[1]",
            json.dumps([{"author": UPDATER}]),
            json.dumps([{"author": UPDATER, "labels": ["a"], "skip": "all"}]),
            json.dumps([{"author": "octocat", "labels": ["🟢 patch"]}]),
            json.dumps([{"author": UPDATER, "labels": []}]),
            json.dumps([{"author": UPDATER, "labels": "🟢 patch"}]),
            json.dumps([{"author": UPDATER, "labels": [" "]}]),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parsed(text)


class TestMatching(unittest.TestCase):
    RULES = (
        Rule(UPDATER, frozenset({"⬆️ update", "🟢 patch"})),
        Rule(UPDATER, frozenset({"⬆️ update"})),
    )

    def test_the_first_rule_whose_labels_all_apply_wins(self):
        self.assertIs(matching(self.RULES, pr(UPDATER, PATCH_LABELS)), self.RULES[0])
        self.assertIs(matching(self.RULES, pr(UPDATER, ["⬆️ update"])), self.RULES[1])

    def test_another_author_matches_nothing(self):
        self.assertIsNone(matching(self.RULES, pr("octocat", PATCH_LABELS)))

    def test_no_rule_matches_nothing(self):
        self.assertIsNone(matching((), pr(UPDATER, PATCH_LABELS)))


if __name__ == "__main__":
    unittest.main()
