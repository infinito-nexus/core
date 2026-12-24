# covers: cli/contributing/pull_request/branch/__main__.py cli/contributing/update/supersede/pulls.py
from __future__ import annotations

import io
import json
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from markdown_it import MarkdownIt

import cli.contributing.pull_request.branch.__main__ as branch_main
from cli.contributing.update.branch.github import COMMENT_AUTHOR
from cli.contributing.update.merge import github as merge_github
from utils.github.branch_name import FORMS, UNKNOWN_PREFIX

REPO = "infinito-nexus/core"
FORK = "someone/core-fork"
HOSTILE = (
    "cloud/@octocat",
    "cloud/`@octocat`",
    "cloud/``@octocat``",
    "cloud/<img/src=x/onerror=alert(1)>",
    "cloud/[x](https://example.org)",
    "cloud/https://example.org",
    "cloud/$(id);id&id|id",
    "cloud/a\n\n@octocat <b>b</b>\n",
    "cloud/{number}",
)


def head(**overrides):
    fields = {
        "ref": "cloud/x",
        "repo": FORK,
        "default_branch": "main",
        "author_type": "User",
    }
    fields.update(overrides)
    return branch_main.Head(**fields)


class FakeGh:
    """
    Args:
        comments: the comments the pull request already has.
    """

    def __init__(self, comments):
        self.comments = comments
        self.writes = []

    def __call__(self, args):
        if args[1] == "--paginate":
            return "\n".join(json.dumps(item) for item in self.comments).encode()
        self.writes.append((args[2], args[3], args[-1]))
        return b"{}"


def enforced(pr_head):
    gh = FakeGh([])
    out = io.StringIO()
    with redirect_stdout(out):
        branch_main.enforce(gh, REPO, 7, pr_head)
    return gh.writes, out.getvalue()


def tokens(body):
    parsed = MarkdownIt("commonmark").enable("table").parse(body)
    return [token for block in parsed for token in (block, *(block.children or []))]


class TestEnforce(unittest.TestCase):
    def test_an_allowed_name_writes_nothing(self):
        writes, _ = enforced(head(ref="feature/x"))
        self.assertEqual(writes, [])

    def test_a_wrong_name_is_explained_before_the_pull_request_closes(self):
        writes, _ = enforced(head())
        self.assertEqual(
            [write[:2] for write in writes],
            [
                ("POST", f"repos/{REPO}/issues/7/comments"),
                ("PATCH", f"repos/{REPO}/pulls/7"),
            ],
        )
        self.assertEqual(writes[1][2], "state=closed")

    def test_a_reopened_pull_request_reuses_its_comment(self):
        own = {"id": 3, "body": f"{branch_main.MARKER}\nold", "login": COMMENT_AUTHOR}
        gh = FakeGh([own])
        with redirect_stdout(io.StringIO()):
            branch_main.enforce(gh, REPO, 7, head())
        self.assertEqual(gh.writes[0][:2], ("PATCH", f"repos/{REPO}/issues/comments/3"))

    def test_the_log_repeats_nothing_of_a_wrong_name(self):
        _, out = enforced(head(ref="cloud/\n::error::x"))
        self.assertEqual(out, f"#7 closed: {UNKNOWN_PREFIX}\n")


class TestStaysOpen(unittest.TestCase):
    def assert_commented_only(self, pr_head):
        writes, _ = enforced(pr_head)
        self.assertEqual([write[0] for write in writes], ["POST"])
        self.assertIn(branch_main.KEPT_OPEN, writes[0][2])

    def test_the_default_branch_of_a_fork_is_closed(self):
        writes, _ = enforced(head(ref="trunk", default_branch="trunk"))
        self.assertEqual(writes[-1][2], "state=closed")

    def test_a_bot_with_a_branch_in_this_repository_is_not_closed(self):
        self.assert_commented_only(
            head(ref="translate/pr-1-de", repo=REPO, author_type="Bot")
        )

    def test_an_alert_autofix_in_this_repository_is_not_closed(self):
        self.assert_commented_only(head(ref="alert-autofix-63b", repo=REPO))

    def test_a_bot_with_a_branch_in_a_fork_is_closed(self):
        writes, _ = enforced(head(author_type="Bot"))
        self.assertEqual(writes[-1][2], "state=closed")

    def test_a_fork_cannot_pass_as_an_alert_autofix(self):
        writes, _ = enforced(head(ref="alert-autofix-x"))
        self.assertEqual(writes[-1][2], "state=closed")

    def test_a_person_with_a_branch_in_this_repository_is_closed(self):
        writes, _ = enforced(head(repo=REPO))
        self.assertEqual(writes[-1][2], "state=closed")


class TestExplanation(unittest.TestCase):
    def body(self, pr_head):
        return branch_main.explanation(pr_head, REPO, 7, UNKNOWN_PREFIX)

    def test_a_hostile_name_adds_only_text(self):
        plain = [token.type for token in tokens(self.body(head()))]
        for ref in HOSTILE:
            with self.subTest(ref=ref):
                found = tokens(self.body(head(ref=ref)))
                self.assertEqual([token.type for token in found], plain)
                shown = next(t.content for t in found if t.type == "code_inline")
                self.assertEqual(shown, ref.replace("\n", "\ufffd"))

    def test_a_name_put_in_without_quoting_would_add_more_than_text(self):
        plain = [token.type for token in tokens(self.body(head()))]
        with patch.object(branch_main, "code_span", str):
            for ref in ("cloud/<b>x</b>", "cloud/[x](https://example.org)"):
                with self.subTest(ref=ref):
                    found = tokens(self.body(head(ref=ref)))
                    self.assertNotEqual([token.type for token in found], plain)

    def test_the_commands_hold_the_suggested_name_and_not_the_wrong_one(self):
        for ref in HOSTILE:
            with self.subTest(ref=ref):
                found = tokens(self.body(head(ref=ref)))
                commands = next(t.content for t in found if t.type == "fence")
                self.assertTrue(
                    re.fullmatch(
                        r"git branch -m (feature/[a-z0-9/-]+)\n"
                        r"git push -u origin \1\n",
                        commands,
                    ),
                    commands,
                )

    def test_a_name_above_the_suggested_one_is_deleted_before_the_push(self):
        for ref, name in (("fix/x", "fix/x/pr-7"), ("feature", "feature/topic")):
            with self.subTest(ref=ref):
                found = tokens(self.body(head(ref=ref)))
                self.assertEqual(
                    next(t.content for t in found if t.type == "fence"),
                    f"git branch -m {name}\n"
                    f"git push origin --delete {ref}\n"
                    f"git push -u origin {name}\n",
                )

    def test_the_default_branch_is_branched_off_and_not_renamed(self):
        found = tokens(self.body(head(ref="main")))
        commands = next(t.content for t in found if t.type == "fence")
        self.assertEqual(
            commands,
            "git switch -c feature/topic\ngit push -u origin feature/topic\n",
        )

    def test_the_new_pull_request_starts_from_the_branch_of_the_same_owner(self):
        links = [t.attrs["href"] for t in tokens(self.body(head())) if t.attrs]
        self.assertIn(
            f"https://github.com/{REPO}/compare/someone:feature/cloud/x?expand=1",
            links,
        )

    def test_every_allowed_form_has_its_example_beside_it(self):
        spans = [
            t.content for t in tokens(self.body(head())) if t.type == "code_inline"
        ]
        for form in FORMS:
            with self.subTest(form=form.form):
                self.assertEqual(spans[spans.index(form.form) + 1], form.example)


class TestScope(unittest.TestCase):
    def scope(self, ref, scope):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return branch_main.main(["scope", f"--ref={ref}", f"--scope={scope}"])

    def test_a_prefix_of_the_scope_passes(self):
        self.assertEqual(self.scope("agent/x", "agents"), 0)

    def test_an_allowed_name_of_another_scope_fails(self):
        self.assertEqual(self.scope("feature/x", "documentation"), 1)

    def test_a_name_that_breaks_a_rule_fails_in_the_scope_of_its_prefix(self):
        self.assertEqual(self.scope("feature/With_Underscore", "full"), 1)

    def test_a_line_break_in_the_name_starts_no_log_line(self):
        err = io.StringIO()
        with redirect_stderr(err):
            branch_main.main(["scope", "--ref=x\n::error::y", "--scope=full"])
        self.assertEqual(len(err.getvalue().splitlines()), 1)


class TestMain(unittest.TestCase):
    def test_enforce_reads_every_value_of_the_event(self):
        argv = ["enforce", f"--repo={REPO}", "--pr=7", "--ref=--pr=8"]
        argv += [f"--head-repo={FORK}", "--head-default-branch=trunk"]
        with patch.object(branch_main, "enforce") as enforce:
            self.assertEqual(branch_main.main([*argv, "--author-type=Bot"]), 0)
        enforce.assert_called_once_with(
            merge_github.run_gh,
            REPO,
            7,
            head(ref="--pr=8", default_branch="trunk", author_type="Bot"),
        )


if __name__ == "__main__":
    unittest.main()
