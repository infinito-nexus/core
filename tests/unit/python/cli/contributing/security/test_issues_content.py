# covers: roles/sys-ctl-hlth-runtime/files/python/script.py
from __future__ import annotations

import subprocess
from unittest import TestCase, main, mock

import cli.contributing.security.issues.__main__ as issues_main

from ._issues_fakes import ROW, body, stamped


class TestContent(TestCase):
    def test_hidden_comment_lines_are_dropped(self):
        self.assertEqual(issues_main.content("a\n<!-- seen 1 -->\nb"), "a\nb")

    def test_an_indented_hidden_line_is_dropped(self):
        self.assertEqual(issues_main.content("a\n  <!-- seen 1 -->\n"), "a")

    def test_negative_control_a_comment_beside_text_is_kept(self):
        self.assertEqual(issues_main.content("a <!-- x -->"), "a <!-- x -->")

    def test_line_endings_and_trailing_blanks_are_ignored(self):
        self.assertEqual(issues_main.content("a  \r\nb\r\n"), "a\nb")

    def test_two_stamps_of_one_text_share_one_content(self):
        text = body([ROW])
        self.assertEqual(
            issues_main.content(stamped(text, "1")),
            issues_main.content(stamped(text, "2")),
        )


class TestRunGhTimeout(TestCase):
    def timeout_of(self, args):
        with mock.patch.object(
            issues_main.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0, stdout=""),
        ) as run:
            issues_main.run_gh(args)
        return run.call_args.kwargs["timeout"]

    def test_bulk_download_gets_the_larger_budget(self):
        budget = self.timeout_of(["run", "download", "1", "--pattern", "x"])
        self.assertEqual(budget, issues_main.GH_DOWNLOAD_TIMEOUT_SECONDS)
        self.assertGreater(budget, issues_main.GH_TIMEOUT_SECONDS)

    def test_other_calls_keep_the_api_budget(self):
        for args in (["api", "repos/o/r"], ["issue", "list"], ["run", "view", "1"]):
            self.assertEqual(self.timeout_of(args), issues_main.GH_TIMEOUT_SECONDS)


if __name__ == "__main__":
    main()
