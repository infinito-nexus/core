# covers: cli/contributing/update/supersede/sweep.py cli/contributing/update/supersede/__main__.py
from __future__ import annotations

import io
import subprocess
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from typing import ClassVar
from unittest.mock import patch

import cli.contributing.update.supersede.__main__ as supersede_main
from cli.contributing.update.branch import github as branch_github
from cli.contributing.update.supersede import sweep as sweep_module

from ._sweep_fakes import (
    APP,
    BOT,
    CI,
    COLLECTOR,
    EXTRA_FILE,
    FILES,
    REPO,
    RUNS,
    context,
    failed_pair,
    sweep,
    via,
)

SHA1 = "1" * 40


class TestTokens(unittest.TestCase):
    def test_runs_are_read_with_the_runs_token_and_prs_written_with_the_app_token(
        self,
    ):
        gh = failed_pair()
        self.assertEqual(sweep(gh, False), [1])
        self.assertEqual(
            (via(gh, "/actions/runs?"), via(gh, "--method")), ({RUNS}, {APP})
        )

    def test_job_steps_of_the_base_merge_check_are_read_with_the_runs_token(self):
        gh = failed_pair()
        gh.steps[1] = [branch_github.MAIN_MERGED_STEP]
        sweep(gh, False, base_merge=True)
        self.assertEqual(via(gh, "/jobs?"), {RUNS})

    def test_swapped_tokens_are_refused_and_close_nothing(self):
        gh = failed_pair()
        swapped = replace(context(gh, False), gh=gh.runs_gh, runs_gh=gh.app)
        with (
            self.assertRaises(subprocess.CalledProcessError),
            redirect_stdout(io.StringIO()),
        ):
            sweep_module.sweep(swapped)
        self.assertEqual(gh.writes, [])


class TestBaseMergeRepair(unittest.TestCase):
    def lagging(self):
        gh = failed_pair()
        gh.steps[1] = [branch_github.MAIN_MERGED_STEP]
        gh.lag = 3
        return gh

    def test_a_pr_the_repair_may_still_merge_stays_open(self):
        gh = self.lagging()
        self.assertEqual(sweep(gh, False, base_merge=True), [])
        self.assertEqual(gh.writes, [])

    def test_without_the_repair_the_same_pr_closes(self):
        self.assertEqual(sweep(self.lagging(), False, base_merge=False), [1])

    def test_a_conflicting_pr_is_taken_over_from_the_repair(self):
        gh = self.lagging()
        gh.mergeable[1] = False
        self.assertEqual(sweep(gh, False, base_merge=True), [1])

    def test_a_head_that_no_longer_lags_is_taken_over(self):
        gh = self.lagging()
        gh.lag = 0
        self.assertEqual(sweep(gh, False, base_merge=True), [1])

    def test_a_run_that_failed_on_another_step_is_not_the_repairs(self):
        gh = self.lagging()
        gh.steps[1] = ["🧪 Run the tests"]
        self.assertEqual(sweep(gh, False, base_merge=True), [1])


class TestConfirmed(unittest.TestCase):
    def test_a_live_run_closes_a_pr_confirmed_at_its_head(self):
        gh = failed_pair()
        self.assertEqual(sweep(gh, False, confirmed=frozenset({(1, "sha1")})), [1])

    def test_a_pr_confirmed_at_another_head_stays_open(self):
        gh = failed_pair()
        self.assertEqual(sweep(gh, False, confirmed=frozenset({(1, "sha0")})), [])
        self.assertEqual(gh.writes, [])

    def test_a_pr_missing_from_the_confirmed_list_stays_open(self):
        gh = failed_pair()
        self.assertEqual(sweep(gh, False, confirmed=frozenset()), [])
        self.assertEqual(gh.writes, [])


class TestForeignCommits(unittest.TestCase):
    COMMITS: ClassVar[dict[int, list[tuple[str, str]]]] = {
        1: [(BOT, "update"), ("octocat", "hand fix")]
    }

    def marker(self, older, head):
        return sweep_module.NOTE_MARKER.format(older=older, head=head)

    def test_an_older_pr_with_a_foreign_commit_is_kept_and_noted_on_the_newest(self):
        gh = failed_pair(commits=self.COMMITS)
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.closed(), [])
        [(target, body)] = gh.posted()
        self.assertEqual(target, 2)
        self.assertIn(self.marker(1, "sha1"), body)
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

    def test_the_own_note_on_the_same_head_is_not_repeated(self):
        comments = {2: [(COLLECTOR, self.marker(1, "sha1") + "\nx")]}
        gh = failed_pair(commits=self.COMMITS, comments=comments)
        sweep(gh, False)
        self.assertEqual(gh.writes, [])

    def test_a_marker_quoted_by_someone_else_does_not_suppress_the_note(self):
        comments = {2: [("octocat", self.marker(1, "sha1"))]}
        gh = failed_pair(commits=self.COMMITS, comments=comments)
        sweep(gh, False)
        self.assertEqual([target for target, _ in gh.posted()], [2])

    def test_a_note_about_an_older_head_does_not_suppress_the_current_one(self):
        comments = {2: [(COLLECTOR, self.marker(1, "sha0"))]}
        gh = failed_pair(commits=self.COMMITS, comments=comments)
        sweep(gh, False)
        self.assertEqual([target for target, _ in gh.posted()], [2])

    def test_a_note_about_another_older_pr_does_not_suppress_this_one(self):
        comments = {2: [(COLLECTOR, self.marker(9, "sha1"))]}
        gh = failed_pair(commits=self.COMMITS, comments=comments)
        sweep(gh, False)
        self.assertEqual([target for target, _ in gh.posted()], [2])


class TestMainSweep(unittest.TestCase):
    BASE: ClassVar[list[str]] = [
        "--repo",
        REPO,
        "--sweep",
        "--author",
        BOT,
        "--collector",
        COLLECTOR,
    ]
    TOKEN: ClassVar[dict[str, str]] = {supersede_main.RUNS_ENV: "t"}

    def main(self, argv, env, closed):
        out = io.StringIO()
        with (
            patch.dict(supersede_main.os.environ, env, clear=True),
            patch.object(supersede_main, "sweep", return_value=closed) as run_sweep,
            patch.object(supersede_main.merge_github, "token_gh") as token_gh,
            redirect_stdout(out),
        ):
            self.assertEqual(supersede_main.main(argv), 0)
        return run_sweep.call_args.args[0], token_gh, out.getvalue()

    def test_the_runs_token_builds_the_runs_runner_and_the_app_runner_writes(self):
        run, token_gh, _ = self.main([*self.BASE, "--dry-run"], self.TOKEN, {})
        token_gh.assert_called_once_with("t")
        self.assertIs(run.runs_gh, token_gh.return_value)
        self.assertIs(run.gh, supersede_main.merge_github.run_gh)
        self.assertEqual((run.dry_run, run.confirmed), (True, None))

    def test_a_dry_run_prints_the_list_to_confirm(self):
        closed = {1: SHA1, 3: "3" * 40}
        _, _, out = self.main([*self.BASE, "--dry-run"], self.TOKEN, closed)
        self.assertIn(f"CONFIRMED=1@{SHA1},3@{'3' * 40}", out)

    def test_a_live_run_is_bound_to_the_confirmed_list(self):
        argv = [*self.BASE, "--base-merge", "--confirmed", f"1@{SHA1}"]
        run, _, _ = self.main(argv, self.TOKEN, {})
        self.assertEqual(run.confirmed, frozenset({(1, SHA1)}))
        self.assertTrue(run.base_merge)

    def test_a_live_run_confirmed_with_any_is_unbound(self):
        argv = [*self.BASE, "--confirmed", supersede_main.ANY]
        run, _, _ = self.main(argv, self.TOKEN, {})
        self.assertIsNone(run.confirmed)

    def refused(self, argv, env):
        with (
            patch.dict(supersede_main.os.environ, env, clear=True),
            patch.object(supersede_main, "sweep") as run_sweep,
            self.assertRaises(SystemExit),
            redirect_stdout(io.StringIO()),
            patch("sys.stderr", io.StringIO()),
        ):
            supersede_main.main(argv)
        run_sweep.assert_not_called()

    def test_a_sweep_without_the_runs_token_is_refused(self):
        self.refused([*self.BASE, "--dry-run"], {})

    def test_a_live_sweep_without_a_confirmed_list_is_refused(self):
        self.refused(self.BASE, self.TOKEN)

    def test_a_malformed_confirmed_entry_is_refused(self):
        self.refused([*self.BASE, "--confirmed", "1@short"], self.TOKEN)

    def test_sweep_mode_needs_the_collector(self):
        argv = ["--repo", REPO, "--sweep", "--author", BOT, "--dry-run"]
        self.refused(argv, self.TOKEN)

    def test_without_sweep_the_pr_is_required(self):
        self.refused(["--repo", REPO], {})


if __name__ == "__main__":
    unittest.main()
