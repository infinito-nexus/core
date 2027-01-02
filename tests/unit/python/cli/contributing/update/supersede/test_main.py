# covers: cli/contributing/update/branch/github.py cli/contributing/update/supersede/__main__.py cli/contributing/update/supersede/pulls.py
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import cli.contributing.update.supersede.__main__ as supersede_main
from cli.contributing.update.branch import github as branch_github

REPO = "infinito-nexus/core"
BOT = "infinito-nexus-updater[bot]"
STREAM = "update/version-sources-dsk-gnt-codex"
OLDER_REF = f"{STREAM}-20261210-abc1234"


def pull_request(number, ref, **overrides):
    pr = {
        "number": number,
        "state": "open",
        "merged": False,
        "mergeable": False,
        "user": {"login": BOT},
        "head": {
            "ref": ref,
            "repo": {"full_name": REPO},
        },
        "base": {"ref": "main"},
    }
    pr.update(overrides)
    return pr


MERGED = pull_request(
    3768,
    ref=f"{STREAM}-20261211-def5678",
    state="closed",
    merged=True,
    mergeable=None,
)


class FakeGh:
    """
    Args:
        merged: the pull request ``supersede`` is called with.
        open_prs: the open pull requests the list endpoint yields; each is
            also served as its own detail read.
    """

    def __init__(self, merged, open_prs):
        self.open_prs = open_prs
        self.details = {pr["number"]: pr for pr in [merged, *open_prs]}
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        if "--method" in args:
            return b"{}"
        if args[1] == "--paginate":
            return "\n".join(json.dumps(pr) for pr in self.open_prs).encode()
        number = int(args[1].rsplit("/", 1)[1])
        return json.dumps(self.details[number]).encode()

    def closed(self):
        return [
            int(call[3].rsplit("/", 1)[1])
            for call in self.calls
            if call[:3] == ["api", "--method", "PATCH"]
        ]

    def commented(self):
        return [
            int(call[3].split("/")[-2])
            for call in self.calls
            if call[:3] == ["api", "--method", "POST"]
        ]


def run(merged, *open_prs):
    gh = FakeGh(merged, list(open_prs))
    with redirect_stdout(io.StringIO()):
        closed = supersede_main.supersede(gh, REPO, merged["number"])
    return closed, gh


class TestStream(unittest.TestCase):
    def test_the_date_and_fingerprint_suffix_is_cut(self):
        self.assertEqual(supersede_main.stream(f"{STREAM}-20261211-def5678"), STREAM)

    def test_a_branch_the_updater_did_not_name_has_no_stream(self):
        for branch in (
            "dependabot/pip/requests-2.32.0",
            "update/docker-image-versions",
            "feature/x-20261211-def5678",
            f"{STREAM}-20261211-XYZ5678",
        ):
            with self.subTest(branch=branch):
                self.assertIsNone(supersede_main.stream(branch))


class TestCandidates(unittest.TestCase):
    def candidates(self, *open_prs):
        found = supersede_main.candidates(MERGED, list(open_prs), REPO)
        return [pr["number"] for pr in found]

    def test_an_older_pr_of_the_same_stream_is_a_candidate(self):
        self.assertEqual(self.candidates(pull_request(3753, OLDER_REF)), [3753])

    def test_another_stream_is_left_alone(self):
        other = pull_request(
            3753, ref="update/version-sources-web-app-x-20261210-abc1234"
        )
        self.assertEqual(self.candidates(other), [])

    def test_a_newer_pr_of_the_same_stream_is_left_alone(self):
        self.assertEqual(self.candidates(pull_request(3770, OLDER_REF)), [])

    def test_another_author_is_left_alone(self):
        self.assertEqual(
            self.candidates(pull_request(3753, OLDER_REF, user={"login": "octocat"})),
            [],
        )

    def test_a_fork_head_is_left_alone(self):
        fork = pull_request(
            3753,
            OLDER_REF,
            head={
                "ref": f"{STREAM}-20261210-abc1234",
                "repo": {"full_name": "octocat/core"},
            },
        )
        self.assertEqual(self.candidates(fork), [])

    def test_a_deleted_fork_head_is_left_alone(self):
        gone = pull_request(3753, OLDER_REF, head={"ref": OLDER_REF, "repo": None})
        self.assertEqual(self.candidates(gone), [])

    def test_a_merged_branch_without_a_stream_has_no_candidates(self):
        dependabot = pull_request(
            3768,
            OLDER_REF,
            head={"ref": "dependabot/pip/x-1", "repo": {"full_name": REPO}},
        )
        self.assertEqual(
            supersede_main.candidates(
                dependabot, [pull_request(3753, OLDER_REF)], REPO
            ),
            [],
        )


class TestSupersede(unittest.TestCase):
    def setUp(self):
        sleeper = patch.object(branch_github.time, "sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_an_older_conflicting_pr_is_commented_and_closed(self):
        closed, gh = run(MERGED, pull_request(3753, OLDER_REF))
        self.assertEqual(closed, [3753])
        self.assertEqual(gh.closed(), [3753])
        self.assertEqual(gh.commented(), [3753])
        self.assertIn("#3768", gh.calls[-2][-1])

    def test_a_pr_that_still_merges_cleanly_stays_open(self):
        closed, gh = run(MERGED, pull_request(3753, OLDER_REF, mergeable=True))
        self.assertEqual((closed, gh.closed(), gh.commented()), ([], [], []))

    def test_a_pr_whose_mergeability_never_settles_stays_open(self):
        closed, gh = run(MERGED, pull_request(3753, OLDER_REF, mergeable=None))
        self.assertEqual((closed, gh.closed(), gh.commented()), ([], [], []))

    def test_a_pr_closed_meanwhile_is_not_touched(self):
        listed = pull_request(3753, OLDER_REF)
        gh = FakeGh(MERGED, [listed])
        gh.details[3753] = pull_request(3753, OLDER_REF, state="closed")
        with redirect_stdout(io.StringIO()):
            closed = supersede_main.supersede(gh, REPO, MERGED["number"])
        self.assertEqual((closed, gh.closed()), ([], []))

    def test_only_the_older_conflicting_pr_of_the_stream_closes(self):
        closed, gh = run(
            MERGED,
            pull_request(3753, OLDER_REF),
            pull_request(3770, OLDER_REF),
            pull_request(3754, ref="update/version-sources-web-app-x-20261210-abc1234"),
            pull_request(3755, OLDER_REF, user={"login": "octocat"}),
        )
        self.assertEqual((closed, gh.closed()), ([3753], [3753]))

    def test_an_unmerged_pr_supersedes_nothing(self):
        open_pr = pull_request(3768, ref=f"{STREAM}-20261211-def5678", mergeable=True)
        closed, gh = run(open_pr, pull_request(3753, OLDER_REF))
        self.assertEqual(closed, [])
        self.assertEqual(len(gh.calls), 1)

    def test_the_open_list_is_paginated_and_filtered_by_base(self):
        _, gh = run(MERGED)
        listing = gh.calls[1]
        self.assertEqual(listing[:2], ["api", "--paginate"])
        self.assertIn("state=open&base=main", listing[2])


class TestMain(unittest.TestCase):
    def test_main_runs_supersede_for_the_given_pr(self):
        with patch.object(supersede_main, "supersede") as run_supersede:
            self.assertEqual(supersede_main.main(["--repo", REPO, "--pr", "3768"]), 0)
        run_supersede.assert_called_once_with(
            supersede_main.merge_github.run_gh, REPO, 3768
        )


if __name__ == "__main__":
    unittest.main()
