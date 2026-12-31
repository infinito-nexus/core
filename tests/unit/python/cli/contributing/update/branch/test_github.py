# covers: cli/contributing/update/branch/github.py
from __future__ import annotations

import json
import unittest
from unittest.mock import Mock, patch

from cli.contributing.update.branch import github

REPO = "infinito-nexus/core"
SHA = "a" * 40


def lines(*objects):
    return "\n".join(json.dumps(item) for item in objects).encode()


def comment(comment_id, body, login=github.COMMENT_AUTHOR):
    return {"id": comment_id, "body": body, "login": login}


class TestUpsertComment(unittest.TestCase):
    def upsert(self, *existing):
        gh = Mock(side_effect=[lines(*existing), b"{}"])
        github.upsert_comment(gh, REPO, 7, github.MARKER, "hello")
        return gh.call_args_list[-1].args[0]

    def test_the_own_marked_comment_is_edited_in_place(self):
        call = self.upsert(comment(1, "unrelated"), comment(2, f"{github.MARKER}\nold"))
        self.assertEqual(
            call[:4], ["api", "--method", "PATCH", f"repos/{REPO}/issues/comments/2"]
        )
        self.assertEqual(call[-1], f"body={github.MARKER}\nhello")

    def test_without_a_marked_comment_a_new_one_is_posted(self):
        call = self.upsert(comment(1, "unrelated"))
        self.assertEqual(
            call[:4], ["api", "--method", "POST", f"repos/{REPO}/issues/7/comments"]
        )

    def test_a_person_quoting_the_marker_keeps_their_comment(self):
        call = self.upsert(comment(3, f"{github.MARKER} quoted", login="octocat"))
        self.assertEqual(call[2], "POST")

    def test_an_own_comment_of_another_kind_quoting_the_marker_stays(self):
        call = self.upsert(comment(4, f"<!-- other -->\n{github.MARKER}"))
        self.assertEqual(call[2], "POST")


class TestReads(unittest.TestCase):
    def setUp(self):
        sleeper = patch.object(github.time, "sleep")
        self.sleep = sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_failed_steps_name_every_failed_step_of_the_latest_attempt(self):
        gh = Mock(return_value=lines({"name": github.MAIN_MERGED_STEP}, {"name": "x"}))
        self.assertEqual(
            github.failed_steps(gh, REPO, 5), {github.MAIN_MERGED_STEP, "x"}
        )
        self.assertIn("filter=latest", gh.call_args.args[0][2])

    def test_behind_compares_the_base_tip_against_the_head(self):
        gh = Mock(return_value=json.dumps({"behind_by": 2, "base": "b" * 40}).encode())
        self.assertEqual(github.behind(gh, REPO, "release/1.x", SHA), (2, "b" * 40))
        self.assertEqual(
            gh.call_args.args[0][1], f"repos/{REPO}/compare/release/1.x...{SHA}"
        )

    def test_a_base_ref_cannot_smuggle_a_query_into_the_path(self):
        gh = Mock(return_value=json.dumps({"behind_by": 0, "base": "b" * 40}).encode())
        github.behind(gh, REPO, "main?x=1#y", SHA)
        self.assertNotIn("?", gh.call_args.args[0][1])

    def test_settled_pull_request_waits_while_mergeable_is_unknown(self):
        reads = [{"mergeable": None}, {"mergeable": None}, {"mergeable": True}]
        gh = Mock(side_effect=[json.dumps(read).encode() for read in reads])
        self.assertEqual(github.settled_pull_request(gh, REPO, 7), reads[-1])
        self.assertEqual(self.sleep.call_count, 2)

    def test_settled_pull_request_gives_up_after_the_last_attempt(self):
        unknown = json.dumps({"mergeable": None}).encode()
        gh = Mock(return_value=unknown)
        pr = github.settled_pull_request(gh, REPO, 7)
        self.assertIsNone(pr["mergeable"])
        self.assertEqual(gh.call_count, github.POLL_ATTEMPTS)

    def test_moved_pull_request_waits_until_the_head_left_the_sha(self):
        reads = [
            {"state": "open", "head": {"sha": SHA}},
            {"state": "open", "head": {"sha": "d" * 40}},
        ]
        gh = Mock(side_effect=[json.dumps(read).encode() for read in reads])
        self.assertEqual(github.moved_pull_request(gh, REPO, 7, SHA), reads[-1])
        self.assertEqual(self.sleep.call_count, 1)

    def test_moved_pull_request_stops_at_a_closed_pull_request(self):
        closed = {"state": "closed", "head": {"sha": SHA}}
        gh = Mock(return_value=json.dumps(closed).encode())
        github.moved_pull_request(gh, REPO, 7, SHA)
        self.assertEqual(gh.call_count, 1)

    def test_moved_pull_request_gives_up_after_the_last_attempt(self):
        unmoved = json.dumps({"state": "open", "head": {"sha": SHA}}).encode()
        gh = Mock(return_value=unmoved)
        github.moved_pull_request(gh, REPO, 7, SHA)
        self.assertEqual(gh.call_count, github.POLL_ATTEMPTS)


if __name__ == "__main__":
    unittest.main()
