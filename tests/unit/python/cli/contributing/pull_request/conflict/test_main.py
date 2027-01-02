# covers: cli/contributing/pull_request/conflict/__main__.py cli/contributing/update/branch/github.py
from __future__ import annotations

import io
import json
import shlex
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from markdown_it import MarkdownIt

import cli.contributing.pull_request.conflict.__main__ as conflict_main
from cli.contributing.update.branch import github as branch_github
from cli.contributing.update.merge import github as merge_github

REPO = "infinito-nexus/core"
BOT = conflict_main.AUTHOR


def comment(body, author):
    return {"body": body, "author": author}


def pull(number, mergeable, *comments):
    return {
        "number": number,
        "mergeable": mergeable,
        "baseRefName": "main",
        "comments": {"nodes": list(comments)},
    }


def open_notice():
    """
    Returns:
        the comment the tool leaves on a pull request in conflict.
    """
    text = conflict_main.due_text(pull(1, "CONFLICTING"), REPO)
    return comment(f"{conflict_main.MARKER}\n{text}", BOT)


def solved_notice():
    return comment(f"{conflict_main.MARKER}\n{conflict_main.SOLVED}", BOT)


class FakeGh:
    """
    Args:
        reads: the open pull requests of each GraphQL read; the last one repeats.
        refused: the pull requests whose comments GitHub refuses to write.
    """

    def __init__(self, reads, refused):
        self.reads = reads
        self.refused = refused
        self.seen = 0
        self.writes = []

    def __call__(self, args):
        if args[1] == "graphql":
            pulls = self.reads[min(self.seen, len(self.reads) - 1)]
            self.seen += 1
            return "\n".join(
                json.dumps(pr, ensure_ascii=False) for pr in pulls
            ).encode()
        if args[1] == "--paginate":
            number = int(args[2].split("/")[4])
            pr = next(pr for pr in self.reads[-1] if pr["number"] == number)
            return "\n".join(
                json.dumps({"id": 90 + number, "body": c["body"], "login": login(c)})
                for c in pr["comments"]["nodes"]
            ).encode()
        if any(args[3].endswith(f"/issues/{n}/comments") for n in self.refused):
            raise subprocess.CalledProcessError(1, "gh")
        self.writes.append((args[2], args[3], args[-1].removeprefix("body=")))
        return b"{}"


def shell_words(line):
    """
    Args:
        line: a command line.

    Returns:
        its words, with every unquoted shell operator as a word of its own.
    """
    words = shlex.shlex(line, posix=True, punctuation_chars=True)
    words.whitespace_split = True
    return list(words)


def login(node):
    return (
        branch_github.COMMENT_AUTHOR
        if node["author"] == BOT
        else node["author"]["login"]
    )


class ConflictTest(unittest.TestCase):
    def run_on(self, *reads, number=None, refused=()):
        self.gh = FakeGh(reads, refused)
        self.out, self.err = io.StringIO(), io.StringIO()
        with (
            patch.object(branch_github.time, "sleep") as self.sleep,
            redirect_stdout(self.out),
            redirect_stderr(self.err),
        ):
            self.code = conflict_main.reconcile(self.gh, REPO, number)
        return self.gh.writes


class TestReconcile(ConflictTest):
    def test_a_new_conflict_gets_one_comment(self):
        writes = self.run_on([pull(7, "CONFLICTING")])
        self.assertEqual(
            writes,
            [("POST", f"repos/{REPO}/issues/7/comments", open_notice()["body"])],
        )

    def test_a_noted_conflict_is_not_written_again(self):
        self.assertEqual(self.run_on([pull(7, "CONFLICTING", open_notice())]), [])

    def test_the_comment_is_marked_solved_once_the_conflict_is_gone(self):
        self.assertEqual(
            self.run_on([pull(7, "MERGEABLE", open_notice())]),
            [("PATCH", f"repos/{REPO}/issues/comments/97", solved_notice()["body"])],
        )

    def test_a_second_conflict_reuses_the_solved_comment(self):
        self.assertEqual(
            self.run_on([pull(7, "CONFLICTING", solved_notice())]),
            [("PATCH", f"repos/{REPO}/issues/comments/97", open_notice()["body"])],
        )

    def test_a_pull_request_without_a_conflict_stays_untouched(self):
        for notes in ((), (solved_notice(),)):
            with self.subTest(notes=len(notes)):
                self.assertEqual(self.run_on([pull(7, "MERGEABLE", *notes)]), [])

    def test_a_copied_comment_of_a_stranger_does_not_count(self):
        body = open_notice()["body"]
        for author in ({"__typename": "User", "login": BOT["login"]}, None):
            with self.subTest(author=author):
                pr = pull(7, "MERGEABLE", comment(body, author))
                self.assertEqual(self.run_on([pr]), [])

    def test_a_line_separator_in_a_comment_does_not_break_the_run(self):
        stranger = comment("a\u0085b\u2028c", {"__typename": "User", "login": "x"})
        pulls = [pull(7, "MERGEABLE", stranger), pull(8, "CONFLICTING")]
        self.assertEqual(len(self.run_on(pulls)), 1)

    def test_a_refused_comment_does_not_stop_the_others(self):
        pulls = [pull(7, "CONFLICTING"), pull(8, "CONFLICTING")]
        writes = self.run_on(pulls, refused=(7,))
        self.assertEqual(
            [write[1] for write in writes], [f"repos/{REPO}/issues/8/comments"]
        )
        self.assertEqual(self.code, 1)
        self.assertEqual(self.err.getvalue(), "#7: CalledProcessError\n")


class TestSettling(ConflictTest):
    def test_an_unknown_state_is_asked_again(self):
        writes = self.run_on([pull(7, "UNKNOWN")], [pull(7, "CONFLICTING")])
        self.assertEqual(len(writes), 1)
        self.assertEqual(self.gh.seen, 2)

    def test_a_state_that_stays_unknown_is_left_to_the_next_run(self):
        pulls = [pull(7, "UNKNOWN", open_notice()), pull(8, "CONFLICTING")]
        writes = self.run_on(pulls)
        self.assertEqual(
            [write[1] for write in writes], [f"repos/{REPO}/issues/8/comments"]
        )
        self.assertEqual(self.gh.seen, branch_github.POLL_ATTEMPTS)
        self.assertEqual(self.sleep.call_count, branch_github.POLL_ATTEMPTS - 1)
        self.assertEqual(self.code, 0)

    def test_one_pull_request_does_not_wait_for_the_others(self):
        pulls = [pull(7, "CONFLICTING"), pull(8, "UNKNOWN"), pull(9, "CONFLICTING")]
        writes = self.run_on(pulls, number=7)
        self.assertEqual(
            [write[1] for write in writes], [f"repos/{REPO}/issues/7/comments"]
        )
        self.sleep.assert_not_called()


class TestText(unittest.TestCase):
    def test_a_hostile_base_name_stays_text(self):
        for ref in (
            "main",
            "$(id);id&id|id",
            "a`@octocat`<img/src=x>",
            "[x](https://example.org)",
        ):
            with self.subTest(ref=ref):
                pr = pull(7, "CONFLICTING") | {"baseRefName": ref}
                parsed = MarkdownIt("commonmark").parse(
                    conflict_main.due_text(pr, REPO)
                )
                spans = [child for block in parsed for child in block.children or []]
                self.assertLessEqual(
                    {span.type for span in spans}, {"text", "code_inline"}
                )
                self.assertEqual(
                    next(s.content for s in spans if s.type == "code_inline"), ref
                )
                fence = next(block for block in parsed if block.type == "fence")
                self.assertEqual(
                    [shell_words(line) for line in fence.content.splitlines()],
                    [
                        ["git", "fetch", f"https://github.com/{REPO}.git", ref],
                        ["git", "merge", "FETCH_HEAD"],
                    ],
                )


class TestMain(unittest.TestCase):
    def test_the_arguments_select_what_is_looked_at(self):
        for extra, number in (([], None), (["--pr=7"], 7)):
            with (
                self.subTest(number=number),
                patch.object(conflict_main, "reconcile", return_value=1) as reconcile,
            ):
                self.assertEqual(conflict_main.main([f"--repo={REPO}", *extra]), 1)
                reconcile.assert_called_once_with(merge_github.run_gh, REPO, number)


if __name__ == "__main__":
    unittest.main()
