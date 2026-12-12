import shutil
import unittest

from ._cancel_script import CANCEL_DIR, CancelScriptMixin

BRANCH_SCRIPT_PATH = CANCEL_DIR / "branch_runs.sh"


@unittest.skipUnless(
    shutil.which("jq"), "jq is required for the shell script under test"
)
class TestCancelBranchRuns(CancelScriptMixin, unittest.TestCase):
    BRANCH_RUNS = """\
{"workflow_runs":[
  {
    "id": 400,
    "path": ".github/workflows/entry-push-latest.yml",
    "event": "push",
    "created_at": "2026-08-25T07:54:12Z",
    "head_sha": "newsha",
    "head_branch": "feature/svc-net-tor",
    "pull_requests": []
  },
  {
    "id": 401,
    "path": ".github/workflows/entry-manual-steer.yml",
    "event": "workflow_dispatch",
    "created_at": "2026-08-24T22:33:34Z",
    "head_sha": "oldsha",
    "head_branch": "feature/svc-net-tor",
    "pull_requests": []
  },
  {
    "id": 402,
    "path": ".github/workflows/entry-push-latest.yml",
    "event": "push",
    "created_at": "2026-08-24T22:25:11Z",
    "head_sha": "oldsha",
    "head_branch": "other-branch",
    "pull_requests": []
  },
  {
    "id": 403,
    "path": ".github/workflows/entry-push-latest.yml",
    "event": "push",
    "created_at": "2026-08-24T22:25:11Z",
    "head_sha": "oldsha",
    "head_branch": "feature/svc-net-tor",
    "pull_requests": []
  }
]}
"""

    def _run_script(self, check=True, **env_overrides):
        return self._run_cancel_script(
            BRANCH_SCRIPT_PATH,
            {"BRANCH": "feature/svc-net-tor", **env_overrides},
            {"queued": self.BRANCH_RUNS},
            check=check,
        )

    def test_tolerates_whitespace_around_allowlist_entries(self):
        _, cancelled = self._run_script(
            INCLUDE_PATHS="  .github/workflows/entry-manual-steer.yml  \n\n",
        )
        self.assertEqual(cancelled, ["401"])

    def test_fails_loudly_when_a_cancel_is_rejected(self):
        result, cancelled = self._run_script(
            check=False,
            GH_FAKE_POST_ERROR="gh: HTTP 403: Resource not accessible by integration",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])
        self.assertIn("ERROR: cancelling run", result.stderr)

    def test_accepts_a_run_that_already_finished(self):
        result, cancelled = self._run_script(
            check=False,
            GH_FAKE_POST_ERROR="gh: HTTP 409: Conflict",
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])
        self.assertIn("already completed", result.stdout)

    def test_keeps_only_the_newest_run_of_the_whole_group(self):
        _, cancelled = self._run_script(KEEP_NEWEST_PER="all")
        self.assertEqual(sorted(cancelled), ["401", "403"])

    def test_rejects_an_unknown_grouping_mode(self):
        result, cancelled = self._run_script(check=False, KEEP_NEWEST_PER="true")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])
        self.assertIn("KEEP_NEWEST_PER must be", result.stderr)

    def test_cancels_every_branch_run_without_exclusions(self):
        _, cancelled = self._run_script()
        self.assertEqual(cancelled, ["400", "401", "403"])

    def test_force_cancels_runs_that_ignore_the_cancel(self):
        _, cancelled = self._run_script(
            KEEP_NEWEST_PER="all",
            FORCE_CANCEL_AFTER_SECONDS="0",
            GH_FAKE_RUN_STATUS="in_progress",
        )
        self.assertEqual(sorted(cancelled), ["401", "403"])
        self.assertEqual(sorted(self.forced), ["401", "403"])

    def test_leaves_runs_that_ended_on_their_own(self):
        _, cancelled = self._run_script(
            KEEP_NEWEST_PER="all",
            FORCE_CANCEL_AFTER_SECONDS="0",
            GH_FAKE_RUN_STATUS="completed",
        )
        self.assertEqual(sorted(cancelled), ["401", "403"])
        self.assertEqual(self.forced, [])

    def test_never_force_cancels_without_the_knob(self):
        _, cancelled = self._run_script(
            KEEP_NEWEST_PER="all",
            GH_FAKE_RUN_STATUS="in_progress",
        )
        self.assertEqual(sorted(cancelled), ["401", "403"])
        self.assertEqual(self.forced, [])

    def test_rejects_a_non_numeric_force_cancel_delay(self):
        result, cancelled = self._run_script(
            check=False, FORCE_CANCEL_AFTER_SECONDS="soon"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])
        self.assertIn("whole number of seconds", result.stderr)

    def test_keeps_runs_outside_the_concurrency_group(self):
        _, cancelled = self._run_script(
            INCLUDE_PATHS=".github/workflows/entry-manual-steer.yml\n",
        )
        self.assertEqual(cancelled, ["401"])

    def test_aborts_on_an_allowlist_that_lists_nothing(self):
        result, cancelled = self._run_script(check=False, INCLUDE_PATHS="  \n \n")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])
        self.assertIn("lists no workflow path", result.stderr)

    def test_stays_green_when_only_some_cancels_are_rejected(self):
        result, cancelled = self._run_script(
            check=False,
            GH_FAKE_POST_ERROR_ONCE="gh: HTTP 403: rate limit",
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(cancelled), 2)
        self.assertIn("WARNING: 1 of 3 run(s) could not be cancelled", result.stderr)

    def test_a_single_transient_rejection_does_not_fail_the_job(self):
        result, cancelled = self._run_script(
            check=False,
            INCLUDE_PATHS=".github/workflows/entry-manual-steer.yml\n",
            GH_FAKE_POST_ERROR="gh: HTTP 404: Not Found",
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])
        self.assertEqual(result.stdout.count("Cancelling run "), 1)

    def test_fails_loudly_when_a_run_listing_fails(self):
        result, cancelled = self._run_script(
            check=False,
            GH_FAKE_GET_ERROR_STATUS="queued",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])

    def test_attempts_every_run_and_stays_green_on_transient_rejections(self):
        result, cancelled = self._run_script(
            check=False,
            GH_FAKE_POST_ERROR="gh: HTTP 500: Internal Server Error",
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])
        self.assertEqual(result.stdout.count("Cancelling run "), 3)
        self.assertIn("3 of 3 run(s) could not be cancelled", result.stderr)

    def test_fails_when_the_token_may_not_cancel(self):
        result, cancelled = self._run_script(
            check=False,
            GH_FAKE_POST_ERROR="gh: Resource not accessible by integration (HTTP 403)",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(cancelled, [])
        self.assertIn("token may not cancel runs", result.stderr)


if __name__ == "__main__":
    unittest.main()
