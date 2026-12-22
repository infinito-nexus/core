# covers: cli/contributing/update/supersede/sweep.py cli/contributing/update/supersede/pulls.py
from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout

from cli.contributing.update.supersede import sweep as sweep_module

from ._sweep_fakes import (
    CI,
    EXTRA_FILE,
    FAILED,
    FILES,
    HELPER,
    FakeGh,
    context,
    failed_pair,
    pull_request,
    sweep,
)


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

    def test_a_pr_against_another_base_is_not_superseded(self):
        gh = FakeGh(
            [pull_request(1, base={"ref": "stable"}), pull_request(2)],
            {1: FILES, 2: FILES},
            {"sha1": FAILED},
        )
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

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

    def test_a_ci_run_restarted_before_the_close_keeps_the_pr_open(self):
        gh = failed_pair()
        gh.later_runs = {"sha1": [*FAILED, ("queued", None, CI)]}
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])


class TestNewestReread(unittest.TestCase):
    def test_a_newest_pr_closed_before_the_close_keeps_the_older_open(self):
        gh = failed_pair()
        gh.fresh = {2: [("open", "sha2"), ("closed", "sha2")]}
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_a_newest_pr_whose_head_moved_keeps_the_older_open(self):
        gh = failed_pair()
        gh.fresh = {2: [("open", "sha2"), ("open", "sha2b")]}
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])

    def test_a_stream_whose_newest_pr_closed_is_skipped(self):
        gh = failed_pair()
        gh.fresh = {2: [("closed", "sha2")]}
        self.assertEqual(sweep(gh, False), [])
        self.assertEqual(gh.writes, [])


class TestDryRun(unittest.TestCase):
    def test_a_dry_run_reports_the_close_and_writes_nothing(self):
        gh = failed_pair()
        out = io.StringIO()
        with redirect_stdout(out):
            closed = sweep_module.sweep(context(gh, True))
        self.assertEqual(closed, {1: "sha1"})
        self.assertEqual(gh.writes, [])
        self.assertIn("#1 would be closed at sha1", out.getvalue())

    def test_a_dry_run_writes_no_note(self):
        gh = failed_pair(commits={1: [("octocat", "hand fix")]})
        out = io.StringIO()
        with redirect_stdout(out):
            sweep_module.sweep(context(gh, True))
        self.assertEqual(gh.writes, [])
        self.assertIn("#1 would be noted on #2", out.getvalue())


if __name__ == "__main__":
    unittest.main()
