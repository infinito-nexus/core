# covers: cli/contributing/update/supersede/__main__.py
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from typing import ClassVar
from unittest.mock import patch

import cli.contributing.update.supersede.__main__ as supersede_main
from utils.roles.mapping import ROLE_FILE_META_SERVICES

REPO = "infinito-nexus/core"
BOT = "infinito-nexus-updater[bot]"
STREAM = "update/version-sources-dsk-gnt-codex"
FILES = [f"roles/a/{ROLE_FILE_META_SERVICES}", f"roles/b/{ROLE_FILE_META_SERVICES}"]
EXTRA_FILE = f"roles/c/{ROLE_FILE_META_SERVICES}"
CI = supersede_main.CI_WORKFLOW
HELPER = ".github/workflows/entry-cancel-superseded.yml"
FAILED = [("completed", "failure", CI), ("completed", "cancelled", CI)]


def pull_request(number, **overrides):
    pr = {
        "number": number,
        "user": {"login": BOT},
        "head": {
            "ref": f"{STREAM}-2026121{number % 10}-abc123{number % 10}",
            "sha": f"sha{number}",
            "repo": {"full_name": REPO},
        },
    }
    pr.update(overrides)
    return pr


def number_of(path):
    return int(path.split("/")[4])


class FakeGh:
    """
    Args:
        prs: the open pull requests.
        files: changed file names per pull request number.
        runs: ``(status, conclusion, workflow path)`` triples per head sha.

    Attributes:
        commits: ``(login, subject)`` pairs per pull request number; a pull
            request without an entry carries one updater commit.
        comments: comment bodies per pull request number.
    """

    def __init__(self, prs, files, runs):
        self.prs = prs
        self.files = files
        self.runs = runs
        self.commits = {pr["number"]: [(BOT, "update")] for pr in prs}
        self.comments = {}
        self.fresh = {}
        self.writes = []

    def __call__(self, args):
        if "--method" in args:
            self.writes.append(list(args))
            return b"{}"
        if len(args) == 2:
            return json.dumps(self.fresh_pull(number_of(args[1]))).encode()
        rows = self.rows(args[2])
        return "\n".join(json.dumps(row) for row in rows).encode()

    def fresh_pull(self, number):
        """
        Returns:
            the pull request as GitHub serves it now: ``fresh[number]`` holds
            ``(state, sha)`` pairs, one consumed per lookup, the last one
            repeating; without an entry it is open at its listed head.
        """
        states = self.fresh.get(number)
        if not states:
            listed = next(pr for pr in self.prs if pr["number"] == number)
            return {"state": "open", "head": {"sha": listed["head"]["sha"]}}
        state, sha = states.pop(0) if len(states) > 1 else states[0]
        return {"state": state, "head": {"sha": sha}}

    def rows(self, path):
        if path.startswith(f"repos/{REPO}/pulls?"):
            return self.prs
        if "/files?" in path:
            return [
                {"filename": name, "previous_filename": None}
                for name in self.files[number_of(path)]
            ]
        if "/commits?" in path:
            return self.commit_rows(number_of(path))
        if "/actions/runs?" in path:
            sha = path.split("head_sha=")[1].split("&")[0]
            return [
                {"status": run[0], "conclusion": run[1], "path": run[2]}
                for run in self.runs.get(sha, [])
            ]
        return [{"body": body} for body in self.comments.get(number_of(path), [])]

    def commit_rows(self, number):
        return [
            {"sha": f"c{number}{index}0000", "login": login, "subject": subject}
            for index, (login, subject) in enumerate(self.commits[number])
        ]

    def closed(self):
        return [
            int(call[3].rsplit("/", 1)[1]) for call in self.writes if call[2] == "PATCH"
        ]

    def posted(self):
        return [
            (int(call[3].split("/")[-2]), call[-1])
            for call in self.writes
            if call[2] == "POST"
        ]


def sweep(gh, dry_run):
    with redirect_stdout(io.StringIO()):
        return supersede_main.sweep(gh, REPO, BOT, dry_run)


FAILED_PAIR = {
    "files": {1: FILES, 2: FILES},
    "runs": {"sha1": FAILED},
    "commits": {},
    "comments": {},
}


def two_prs(files, runs, commits, comments):
    gh = FakeGh([pull_request(1), pull_request(2)], files, runs)
    gh.commits = {**gh.commits, **commits}
    gh.comments = comments
    return gh


def failed_pair(**overrides):
    case = {**FAILED_PAIR, **overrides}
    return two_prs(case["files"], case["runs"], case["commits"], case["comments"])


class TestSweep(unittest.TestCase):
    def test_an_older_pr_with_the_same_files_and_failed_runs_is_closed(self):
        gh = failed_pair()
        self.assertEqual(sweep(gh, False), [1])
        self.assertEqual(gh.closed(), [1])
        self.assertIn("#2", gh.posted()[0][1])

    def test_the_newest_pr_is_never_closed(self):
        gh = failed_pair(runs={"sha1": FAILED, "sha2": FAILED})
        sweep(gh, False)
        self.assertNotIn(2, gh.closed())

    def test_an_older_pr_with_a_subset_of_the_files_is_closed(self):
        gh = failed_pair(files={1: FILES[:1], 2: FILES})
        self.assertEqual(sweep(gh, False), [1])

    def test_an_older_pr_with_an_extra_file_stays_open(self):
        gh = failed_pair(files={1: [*FILES, EXTRA_FILE], 2: FILES})
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_an_older_pr_with_a_run_in_progress_stays_open(self):
        gh = failed_pair(runs={"sha1": [*FAILED, ("in_progress", None, CI)]})
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_an_older_pr_with_a_queued_helper_run_stays_open(self):
        gh = failed_pair(runs={"sha1": [*FAILED, ("queued", None, HELPER)]})
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_an_older_pr_with_a_successful_ci_run_stays_open(self):
        gh = failed_pair(runs={"sha1": [*FAILED, ("completed", "success", CI)]})
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_finished_helper_runs_do_not_keep_a_pr_open(self):
        helpers = [("completed", "success", HELPER), ("completed", "skipped", HELPER)]
        gh = failed_pair(runs={"sha1": [*FAILED, *helpers]})
        self.assertEqual(sweep(gh, False), [1])

    def test_a_skipped_ci_run_is_ignored(self):
        gh = failed_pair(runs={"sha1": [*FAILED, ("completed", "skipped", CI)]})
        self.assertEqual(sweep(gh, False), [1])

    def test_an_older_pr_with_only_helper_runs_stays_open(self):
        gh = failed_pair(runs={"sha1": [("completed", "failure", HELPER)]})
        self.assertEqual(sweep(gh, False), [])

    def test_an_older_pr_with_only_a_skipped_ci_run_stays_open(self):
        gh = failed_pair(runs={"sha1": [("completed", "skipped", CI)]})
        self.assertEqual(sweep(gh, False), [])

    def test_an_older_pr_without_any_run_stays_open(self):
        gh = failed_pair(runs={"sha9": FAILED})
        self.assertEqual(sweep(gh, False), [])

    def test_a_stream_with_one_pr_is_left_alone(self):
        gh = FakeGh([pull_request(1)], {1: FILES}, {"sha1": FAILED})
        self.assertEqual(sweep(gh, False), [])

    def test_a_pr_of_another_author_or_a_fork_is_not_part_of_the_stream(self):
        foreign = pull_request(1, user={"login": "octocat"})
        fork = pull_request(3)
        fork["head"]["repo"] = {"full_name": "octocat/core"}
        gh = FakeGh(
            [foreign, fork, pull_request(2)],
            {1: FILES, 2: FILES, 3: FILES},
            {"sha1": FAILED, "sha3": FAILED},
        )
        self.assertEqual(sweep(gh, False), [])

    def test_each_stream_keeps_its_own_newest_pr(self):
        other = "update/other-20261211-abc1234"
        first = pull_request(3)
        first["head"]["ref"] = other
        second = pull_request(4)
        second["head"]["ref"] = other.replace("20261211", "20261212")
        gh = FakeGh(
            [pull_request(1), pull_request(2), first, second],
            {1: FILES, 2: FILES, 3: FILES, 4: FILES},
            {"sha1": FAILED, "sha3": FAILED},
        )
        self.assertEqual(sweep(gh, False), [1, 3])


class TestFreshHead(unittest.TestCase):
    def test_ci_is_checked_against_the_fresh_head_not_the_listed_one(self):
        gh = failed_pair(runs={"sha1": FAILED, "sha1b": [("queued", None, CI)]})
        gh.fresh = {1: [("open", "sha1b")]}
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_a_fresh_head_with_failed_runs_closes_even_if_the_listed_one_has_none(
        self,
    ):
        gh = failed_pair(runs={"sha1b": FAILED})
        gh.fresh = {1: [("open", "sha1b")]}
        self.assertEqual(sweep(gh, False), [1])
        self.assertEqual(gh.closed(), [1])

    def test_a_head_that_moves_between_check_and_close_is_not_closed(self):
        gh = failed_pair()
        gh.fresh = {1: [("open", "sha1"), ("open", "sha1b")]}
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_a_head_that_moves_before_a_note_is_not_noted(self):
        gh = failed_pair(commits={1: [("octocat", "hand fix")]})
        gh.fresh = {1: [("open", "sha1"), ("open", "sha1b")]}
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_a_pr_that_is_no_longer_open_is_skipped(self):
        gh = failed_pair()
        gh.fresh = {1: [("closed", "sha1")]}
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])


class TestForeignCommits(unittest.TestCase):
    COMMITS: ClassVar[dict[int, list[tuple[str, str]]]] = {
        1: [(BOT, "update"), ("octocat", "hand fix")]
    }

    def test_an_older_pr_with_a_foreign_commit_is_kept_and_noted_on_the_newest(self):
        gh = failed_pair(commits=self.COMMITS)
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.closed(), [])
        [(target, body)] = gh.posted()
        self.assertEqual(target, 2)
        self.assertIn("#1", body)
        self.assertIn("hand fix", body)
        self.assertNotIn("` update", body)

    def test_no_note_when_the_ci_of_the_older_pr_is_not_failed(self):
        runs = {"sha1": [("completed", "success", CI)]}
        gh = failed_pair(runs=runs, commits=self.COMMITS)
        sweep(gh, False)
        self.assertEqual(gh.writes, [])

    def test_no_note_when_the_older_pr_has_an_extra_file(self):
        files = {1: [*FILES, EXTRA_FILE], 2: FILES}
        gh = failed_pair(files=files, commits=self.COMMITS)
        sweep(gh, False)
        self.assertEqual(gh.writes, [])

    def test_the_note_is_not_repeated(self):
        marker = supersede_main.NOTE_MARKER.format(older=1)
        gh = failed_pair(commits=self.COMMITS, comments={2: [marker + "\nx"]})
        sweep(gh, False)
        self.assertEqual(gh.writes, [])

    def test_a_note_about_another_older_pr_does_not_suppress_this_one(self):
        marker = supersede_main.NOTE_MARKER.format(older=9)
        gh = failed_pair(commits=self.COMMITS, comments={2: [marker]})
        sweep(gh, False)
        self.assertEqual([target for target, _ in gh.posted()], [2])


class TestDryRun(unittest.TestCase):
    def test_a_dry_run_reports_the_close_and_writes_nothing(self):
        gh = failed_pair()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(supersede_main.sweep(gh, REPO, BOT, True), [1])
        self.assertEqual(gh.writes, [])
        self.assertIn("#1 would be closed", out.getvalue())

    def test_a_dry_run_writes_no_note(self):
        gh = failed_pair(commits={1: [("octocat", "hand fix")]})
        out = io.StringIO()
        with redirect_stdout(out):
            supersede_main.sweep(gh, REPO, BOT, True)
        self.assertEqual(gh.writes, [])
        self.assertIn("#1 would be noted on #2", out.getvalue())


class TestMainSweep(unittest.TestCase):
    def test_sweep_mode_passes_the_arguments_to_the_sweep(self):
        argv = ["--repo", REPO, "--sweep", "--author", BOT, "--dry-run"]
        with patch.object(supersede_main, "sweep") as run_sweep:
            self.assertEqual(supersede_main.main(argv), 0)
        run_sweep.assert_called_once_with(
            supersede_main.merge_github.run_gh, REPO, BOT, True
        )

    def test_sweep_mode_runs_for_real_without_the_flag(self):
        with patch.object(supersede_main, "sweep") as run_sweep:
            supersede_main.main(["--repo", REPO, "--sweep", "--author", BOT])
        self.assertFalse(run_sweep.call_args.args[3])

    def test_sweep_mode_needs_the_author(self):
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
            supersede_main.main(["--repo", REPO, "--sweep"])

    def test_without_sweep_the_pr_is_required(self):
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
            supersede_main.main(["--repo", REPO])


if __name__ == "__main__":
    unittest.main()
