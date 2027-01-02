import json
import shutil
import unittest

from ._cancel_script import CANCEL_DIR, CancelScriptMixin

SCRIPT_PATH = CANCEL_DIR / "pull_request_runs.sh"
PR_ENV = {
    "PR_NUMBER": "106",
    "PR_HEAD_REF": "feature/makefile-wsl2",
    "PR_HEAD_SHA": "deadbeef",
    "PR_HEAD_REPOSITORY": "AlejandroRomanIbanez/core",
    "INCLUDE_PATHS": "",
    "KEEP_NEWEST_PER": "",
    "CURRENT_RUN_ID": "6",
}


@unittest.skipUnless(
    shutil.which("jq"), "jq is required for the shell script under test"
)
class TestCancelPullRequestRuns(CancelScriptMixin, unittest.TestCase):
    def _run_script(self, runs_by_status, **env_overrides):
        return self._run_cancel_script(
            SCRIPT_PATH, {**PR_ENV, **env_overrides}, runs_by_status
        )

    def test_cancels_matching_fork_run_when_pull_request_association_is_missing(self):
        in_progress_runs = """\
{"workflow_runs":[
  {
    "id": 297,
    "event": "pull_request",
    "head_sha": "merge-sha-not-pr-head",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": []
  }
]}
"""
        _, cancelled = self._run_script({"in_progress": in_progress_runs})
        self.assertEqual(cancelled, ["297"])

    def test_does_not_cancel_run_from_other_fork_with_same_branch_name(self):
        in_progress_runs = """\
{"workflow_runs":[
  {
    "id": 297,
    "event": "pull_request",
    "head_sha": "merge-sha-not-pr-head",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": []
  },
  {
    "id": 298,
    "event": "pull_request",
    "head_sha": "another-merge-sha",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "someone-else/core"},
    "pull_requests": []
  }
]}
"""
        _, cancelled = self._run_script({"in_progress": in_progress_runs})
        self.assertEqual(cancelled, ["297"])

    def test_cancels_run_via_head_sha_when_branch_metadata_differs(self):
        in_progress_runs = """\
{"workflow_runs":[
  {
    "id": 299,
    "event": "pull_request_target",
    "display_title": "pull_request_target / PR #106 / synchronize / AlejandroRomanIbanez:feature/makefile-wsl2",
    "head_sha": "deadbeef",
    "head_branch": "unexpected-branch-name",
    "head_repository": {"full_name": "base-repo/core"},
    "pull_requests": []
  }
]}
"""
        _, cancelled = self._run_script({"in_progress": in_progress_runs})
        self.assertEqual(cancelled, ["299"])

    def test_head_sha_never_cancels_another_pull_requests_runs(self):
        in_progress_runs = """\
{"workflow_runs":[
  {
    "id": 340,
    "event": "pull_request",
    "head_sha": "deadbeef",
    "head_branch": "fix/victim",
    "head_repository": {"full_name": "base-repo/core"},
    "pull_requests": [{"number": 107}]
  },
  {
    "id": 341,
    "event": "pull_request_target",
    "display_title": "pull_request_target / PR #1061 / synchronize / victim:fix/victim",
    "head_sha": "deadbeef",
    "head_branch": "main",
    "head_repository": {"full_name": "base-repo/core"},
    "pull_requests": []
  },
  {
    "id": 342,
    "event": "pull_request",
    "head_sha": "deadbeef",
    "head_branch": "fix/victim",
    "head_repository": {"full_name": "victim/core"},
    "pull_requests": []
  },
  {
    "id": 343,
    "event": "pull_request",
    "head_sha": "deadbeef",
    "head_branch": "other-branch",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": []
  }
]}
"""
        _, cancelled = self._run_script({"in_progress": in_progress_runs})
        self.assertEqual(cancelled, ["343"])

    def test_head_sha_never_cancels_a_rival_pull_request_on_the_same_head(self):
        in_progress_runs = """\
{"workflow_runs":[
  {
    "id": 344,
    "event": "pull_request",
    "head_sha": "deadbeef",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": []
  }
]}
"""
        result, cancelled = self._run_script(
            {
                "in_progress": in_progress_runs,
                "pulls": '[{"number": 107, "head": {"ref": "feature/makefile-wsl2"}}]\n',
            },
        )
        self.assertEqual(cancelled, [])
        self.assertIn("Branch fallback disabled", result.stdout)

    NEWEST_PER_GROUP_RUNS = """\
{"workflow_runs":[
  {
    "id": 300,
    "event": "pull_request",
    "path": ".github/workflows/entry-pr-change-orchestrate.yml",
    "created_at": "2026-08-24T22:25:11Z",
    "head_sha": "oldsha",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"number": 106}]
  },
  {
    "id": 301,
    "event": "pull_request",
    "path": ".github/workflows/entry-pr-change-orchestrate.yml",
    "created_at": "2026-08-25T07:54:16Z",
    "head_sha": "newsha",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"number": 106}]
  },
  {
    "id": 302,
    "event": "pull_request_target",
    "path": ".github/workflows/entry-pr-change-orchestrate.yml",
    "created_at": "2026-08-25T07:54:15Z",
    "head_sha": "newsha",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"number": 106}]
  }
]}
"""

    FORK_SHAPED_RUNS = """\
{"workflow_runs":[
  {
    "id": 320,
    "event": "pull_request",
    "created_at": "2026-08-24T22:25:11Z",
    "head_sha": "oldsha",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": []
  }
]}
"""

    def test_cancels_a_fork_run_when_the_head_is_unambiguous(self):
        _, cancelled = self._run_script({"queued": self.FORK_SHAPED_RUNS})
        self.assertEqual(cancelled, ["320"])

    def test_keeps_fork_runs_when_another_pull_request_shares_the_head(self):
        result, cancelled = self._run_script(
            {
                "queued": self.FORK_SHAPED_RUNS,
                "pulls": (
                    '[{"number": 106, "head": {"ref": "feature/makefile-wsl2"}},'
                    ' {"number": 107, "head": {"ref": "feature/makefile-wsl2"}}]\n'
                ),
            },
        )
        self.assertEqual(cancelled, [])
        self.assertIn("Branch fallback disabled", result.stdout)

    def test_cancels_a_run_whose_association_names_this_pull_request(self):
        queued_runs = """\
{"workflow_runs":[
  {
    "id": 310,
    "event": "pull_request",
    "created_at": "2026-08-24T22:25:11Z",
    "head_sha": "oldsha",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"no_number_field": true}]
  }
]}
"""
        _, cancelled = self._run_script({"queued": queued_runs})
        self.assertEqual(cancelled, ["310"])

    def test_keeps_a_run_associated_with_a_different_pull_request(self):
        queued_runs = """\
{"workflow_runs":[
  {
    "id": 311,
    "event": "pull_request",
    "created_at": "2026-08-24T22:25:11Z",
    "head_sha": "oldsha",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"number": 999}]
  }
]}
"""
        _, cancelled = self._run_script({"queued": queued_runs})
        self.assertEqual(cancelled, [])

    DELETED_FORK_RUNS = """\
{"workflow_runs":[
  {
    "id": 330,
    "event": "pull_request",
    "created_at": "2026-08-24T22:25:11Z",
    "head_sha": "oldsha",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": []
  }
]}
"""

    def test_cancels_runs_of_a_pull_request_whose_fork_was_deleted(self):
        _, cancelled = self._run_script(
            {"queued": self.DELETED_FORK_RUNS}, PR_HEAD_REPOSITORY=""
        )
        self.assertEqual(cancelled, ["330"])

    def test_keeps_them_when_another_pull_request_shares_the_branch(self):
        result, cancelled = self._run_script(
            {
                "queued": self.DELETED_FORK_RUNS,
                "pulls": '[{"number": 107, "head": {"ref": "feature/makefile-wsl2"}}]\n',
            },
            PR_HEAD_REPOSITORY="",
        )
        self.assertEqual(cancelled, [])
        self.assertIn("Branch fallback disabled", result.stdout)

    def test_keeps_the_newest_run_of_every_event(self):
        _, cancelled = self._run_script(
            {"queued": self.NEWEST_PER_GROUP_RUNS}, KEEP_NEWEST_PER="event"
        )
        self.assertEqual(cancelled, ["300"])

    OPENED_AND_LABELED_RUNS = """\
{"workflow_runs":[
  {
    "id": 310,
    "event": "pull_request",
    "display_title": "pull_request / PR #106 / opened / infinito-nexus:update/x",
    "created_at": "2026-12-10T15:52:26Z",
    "head_sha": "deadbeef",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"number": 106}]
  },
  {
    "id": 311,
    "event": "pull_request",
    "display_title": "pull_request / PR #106 / labeled / infinito-nexus:update/x",
    "created_at": "2026-12-10T15:52:27Z",
    "head_sha": "deadbeef",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"number": 106}]
  }
]}
"""

    def test_a_labeled_run_never_supersedes_the_opened_run(self):
        _, cancelled = self._run_script(
            {"queued": self.OPENED_AND_LABELED_RUNS}, KEEP_NEWEST_PER="event"
        )
        self.assertEqual(cancelled, [])

    def _listed_run(self, run_id, action, sha, minute):
        """
        Args:
            run_id: Id of the run.
            action: Pull request action in its title.
            sha: Head commit it tests.
            minute: Minute it started.

        Returns:
            The run of this pull request as GitHub lists it.
        """
        return {
            "id": run_id,
            "event": "pull_request",
            "display_title": f"pull_request / PR #106 / {action} / x:y",
            "created_at": f"2026-12-10T15:{minute}:00Z",
            "head_sha": sha,
            "head_branch": "feature/makefile-wsl2",
            "pull_requests": [{"number": 106}],
        }

    def test_a_new_commit_ends_the_sweep_a_label_started(self):
        runs = [
            self._listed_run(320, "opened", "old", 10),
            self._listed_run(321, "labeled", "old", 11),
            self._listed_run(322, "synchronize", "new", 12),
        ]
        label = self._listed_run(323, "labeled", "new", 13)
        for active in (runs, [*runs, label]):
            with self.subTest(runs=len(active)):
                _, cancelled = self._run_script(
                    {"queued": json.dumps({"workflow_runs": active})},
                    KEEP_NEWEST_PER="event",
                    PR_HEAD_SHA="old",
                )
                self.assertEqual(sorted(cancelled), ["320", "321"])

    def test_close_cleanup_cancels_labeled_runs_too(self):
        _, cancelled = self._run_script({"in_progress": self.OPENED_AND_LABELED_RUNS})
        self.assertEqual(sorted(cancelled), ["310", "311"])

    def test_keeps_the_newest_run_even_when_the_head_sha_moved_on(self):
        _, cancelled = self._run_script(
            {"queued": self.NEWEST_PER_GROUP_RUNS},
            KEEP_NEWEST_PER="event",
            PR_HEAD_SHA="a-third-sha-nobody-has-a-run-for",
        )
        self.assertEqual(cancelled, ["300"])

    def test_keeps_pull_request_runs_outside_the_concurrency_group(self):
        queued_runs = """\
{"workflow_runs":[
  {
    "id": 302,
    "event": "pull_request",
    "path": ".github/workflows/entry-pr-change-orchestrate.yml",
    "head_sha": "cafebabe",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"number": 106}]
  },
  {
    "id": 303,
    "event": "pull_request_target",
    "path": ".github/workflows/entry-pr-open-dependabot-close.yml",
    "head_sha": "cafebabe",
    "head_branch": "feature/makefile-wsl2",
    "head_repository": {"full_name": "AlejandroRomanIbanez/core"},
    "pull_requests": [{"number": 106}]
  }
]}
"""
        _, cancelled = self._run_script(
            {"queued": queued_runs},
            INCLUDE_PATHS=".github/workflows/entry-pr-change-orchestrate.yml",
        )
        self.assertEqual(cancelled, ["302"])


if __name__ == "__main__":
    unittest.main()
