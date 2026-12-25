# covers: utils/github/branch_name.py docs/contributing/artefact/git/branch.md
from __future__ import annotations

import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.github.branch_name import (
    FORMS,
    NO_KEBAB,
    NO_TICKET,
    NO_TOPIC,
    PATTERNS,
    SCOPE_PREFIXES,
    UNKNOWN_PREFIX,
    broken_rule,
    matched_prefix,
    suggested_name,
)

BRANCH_PAGE = PROJECT_ROOT / "docs" / "contributing" / "artefact" / "git" / "branch.md"
REFUSED = {
    "cloud/x": UNKNOWN_PREFIX,
    "perf/x": UNKNOWN_PREFIX,
    "feat/x": UNKNOWN_PREFIX,
    "Feature/x": UNKNOWN_PREFIX,
    "main": UNKNOWN_PREFIX,
    "patch-1": UNKNOWN_PREFIX,
    "alert-autofix/12": UNKNOWN_PREFIX,
    "alert-autofix-63b": UNKNOWN_PREFIX,
    "": UNKNOWN_PREFIX,
    "feature": NO_TOPIC,
    "dependabot/": NO_TOPIC,
    "feature/With_Underscore": NO_KEBAB,
    "feature/a--b": NO_KEBAB,
    "feature/a//b": NO_KEBAB,
    "feature/php-8.3": NO_KEBAB,
    "fix/one-part": NO_TICKET,
}
HOSTILE = (
    "feature/x\n",
    "feature/a\nb",
    "dependabot/a\n::error::b",
    "feature/@someone",
    "feature/`id`",
    "feature/$(id);id&id|id",
    "feature/<img/src=x>",
    "feature/[x](https://example.org)",
    "@someone",
    "`",
    "/",
)


def table(heading: str) -> list[tuple[str, ...]]:
    """
    Args:
        heading: the first cell of the header row of a table in ``branch.md``.

    Returns:
        the cells of every body row, without the backticks around them.
    """
    lines = iter(read_text(str(BRANCH_PAGE)).splitlines())
    for line in lines:
        if line.startswith(f"| {heading} |"):
            break
    next(lines)
    rows: list[tuple[str, ...]] = []
    for line in lines:
        if not line.startswith("|"):
            break
        rows.append(tuple(cell.strip().strip("`") for cell in line.split("|")[1:-1]))
    return rows


class TestBranchPage(unittest.TestCase):
    def test_the_naming_table_lists_exactly_the_forms_of_the_module(self):
        self.assertEqual(table("Case"), [tuple(form) for form in FORMS])

    def test_the_impact_table_lists_exactly_the_prefixes_of_the_module(self):
        self.assertEqual(
            {row[0] for row in table("Branch prefix")},
            set(PATTERNS),
        )

    def test_every_example_breaks_no_rule(self):
        for row in table("Case"):
            with self.subTest(example=row[-1]):
                self.assertIsNone(broken_rule(row[-1]))

    def test_every_form_belongs_to_the_prefix_its_example_matches(self):
        for form in FORMS:
            with self.subTest(form=form.form):
                self.assertTrue(form.form.startswith(matched_prefix(form.example)))


class TestBrokenRule(unittest.TestCase):
    def test_a_wrong_name_breaks_the_rule_that_fits_it(self):
        for name, rule in REFUSED.items():
            with self.subTest(name=name):
                self.assertEqual(broken_rule(name), rule)

    def test_a_hostile_name_only_ever_yields_a_fixed_sentence(self):
        rules = {UNKNOWN_PREFIX, NO_TOPIC, NO_KEBAB, NO_TICKET}
        for name in HOSTILE:
            with self.subTest(name=name):
                self.assertIn(broken_rule(name), rules)

    def test_an_alert_id_of_other_digits_than_ascii_is_refused(self):
        self.assertIsNone(matched_prefix("alert-autofix-\u0663"))


class TestScopes(unittest.TestCase):
    def test_every_prefix_belongs_to_exactly_one_scope(self):
        listed = [prefix for scope in SCOPE_PREFIXES.values() for prefix in scope]
        self.assertEqual(sorted(listed), sorted(PATTERNS))


class TestSuggestedName(unittest.TestCase):
    def test_a_suggestion_breaks_no_rule(self):
        for name in (*REFUSED, *HOSTILE, "fix", "fix/", "FIX/_", "docs/\u00c4 B"):
            with self.subTest(name=name):
                self.assertIsNone(broken_rule(suggested_name(name, 7)))

    def test_a_suggestion_never_lies_above_the_wrong_name(self):
        for name in ("feature/x/_", "fix/a/b/_", "fix/a/pr-7/_/_", "update/x/%"):
            with self.subTest(name=name):
                self.assertFalse(name.startswith(f"{suggested_name(name, 7)}/"))

    def test_a_suggestion_holds_nothing_a_shell_reads_as_syntax(self):
        for name in HOSTILE:
            with self.subTest(name=name):
                self.assertTrue(re.fullmatch(r"[a-z0-9/-]+", suggested_name(name, 7)))

    def test_a_common_short_form_becomes_the_prefix_it_stands_for(self):
        self.assertEqual(suggested_name("feat/x", 7), "feature/x")
        self.assertEqual(suggested_name("docs/a/b", 7), "documentation/a/b")

    def test_an_unknown_prefix_stays_as_a_part_of_the_topic(self):
        self.assertEqual(suggested_name("cloud/x", 7), "feature/cloud/x")

    def test_capitals_and_separators_become_kebab_case(self):
        self.assertEqual(
            suggested_name("Feature/With_Underscore", 7), "feature/with-underscore"
        )

    def test_a_fix_without_a_ticket_gets_the_pull_request_as_its_ticket(self):
        self.assertEqual(suggested_name("fix/one-part", 7), "fix/one-part/pr-7")


if __name__ == "__main__":
    unittest.main()
