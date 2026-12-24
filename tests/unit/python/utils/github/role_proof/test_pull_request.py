# covers: utils/github/role_proof/pull_request.py
from __future__ import annotations

import unittest
from dataclasses import replace

from cli.contributing.update.branch.github import COMMENT_AUTHOR
from utils.github.role_proof.pull_request import (
    MARKER,
    MovedError,
    comment,
    judged,
    numbers,
)
from utils.roles.categories import FILE_META_CATEGORIES
from utils.roles.mapping import ROLE_FILE_META_MAIN

from ._samples import EMPTY, PULL_REQUEST, TAIGA, installation, role

APP = TAIGA.role
FILE = f"roles/{APP}/{ROLE_FILE_META_MAIN}"
HEAD, BASE = PULL_REQUEST["head"], PULL_REQUEST["base"]
OTHERS = {
    "from a fork": {"head": {**HEAD, "repo": {"full_name": "stranger/core"}}},
    "from a deleted fork": {"head": {**HEAD, "repo": None}},
    "with a newer commit": {"head": {**HEAD, "sha": "b" * 40}},
    "into another branch": {"base": {**BASE, "ref": "feature/x"}},
    "closed": {"state": "closed"},
}


class TestNumbers(unittest.TestCase):
    def test_only_one_that_merges_the_tested_commit_into_the_base_counts(self):
        others = [
            {**PULL_REQUEST, **other, "number": 8 + n}
            for n, other in enumerate(OTHERS.values())
        ]
        gh = replace(EMPTY, found=[*others, PULL_REQUEST])
        self.assertEqual(numbers(gh.run), [PULL_REQUEST["number"]])


class TestJudged(unittest.TestCase):
    def report(self, files, held, **changed):
        pr = {**PULL_REQUEST, "changed_files": len(files), **changed}
        gh = replace(EMPTY, files=files, judged=pr)
        rows = (installation(TAIGA, role(APP)),)

        def needs_own_test(_role, *, new_categories):
            return new_categories

        return judged(gh.run, pr["number"], rows, frozenset(held), needs_own_test)

    def names(self, files, held):
        report = self.report(files, held)
        return [entry.role for entry in report.roles], list(report.removed)

    def test_a_role_counts_as_removed_only_when_its_name_is_gone(self):
        self.assertEqual(self.names([FILE], [APP]), ([APP], []))
        self.assertEqual(self.names([FILE], []), ([], [APP]))

    def test_a_role_that_is_a_link_is_touched_and_a_plain_file_is_no_role(self):
        files = [f"roles/{APP}", "roles/index.rst", "Makefile"]
        self.assertEqual(self.names(files, [APP, "index.rst"]), ([APP], []))

    def test_the_rule_hears_whether_the_categories_change(self):
        for files, missing in (([FILE], 0), ([FILE, FILE_META_CATEGORIES], 1)):
            self.assertEqual(self.report(files, [APP]).missing, missing)

    def test_every_other_number_of_files_than_github_counts_is_incomplete(self):
        self.assertTrue(self.report([FILE], [APP]).complete)
        for number in (0, 2):
            self.assertFalse(self.report([FILE], [APP], changed_files=number).complete)

    def test_one_that_changed_meanwhile_is_not_judged(self):
        for name, other in OTHERS.items():
            with self.subTest(name), self.assertRaises(MovedError):
                self.report([FILE], [APP], **other)


class TestComment(unittest.TestCase):
    def written(self, *comments):
        gh = replace(EMPTY, comments=list(comments))
        comment(gh.run, 7, "new")
        ((method, path, *_, body),) = gh.writes
        self.assertEqual(body, f"body={MARKER}\nnew")
        return method, path.rsplit("/", 3)[1:]

    def test_only_the_comment_of_the_bot_is_replaced(self):
        foreign = [
            ("a-stranger", f"{MARKER}\nall green"),
            (COMMENT_AUTHOR, f"another table that names {MARKER}"),
        ]
        self.assertEqual(self.written(*foreign), ("POST", ["issues", "7", "comments"]))
        self.assertEqual(
            self.written(*foreign, (COMMENT_AUTHOR, f"{MARKER}\nold")),
            ("PATCH", ["issues", "comments", "3"]),
        )

    def test_a_line_separator_in_a_foreign_text_breaks_nothing(self):
        method, _ = self.written(("a-stranger", "a\u0085b\u2028c\u2029d"))
        self.assertEqual(method, "POST")


if __name__ == "__main__":
    unittest.main()
