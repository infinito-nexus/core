# covers: cli/contributing/update/branch/__main__.py cli/contributing/update/branch/github.py cli/contributing/update/merge/github.py
from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cli.contributing.update.branch.__main__ as branch_main
from cli.contributing.update.branch import github as branch_github
from cli.contributing.update.branch.github import MAIN_MERGED_STEP, POLL_ATTEMPTS
from cli.contributing.update.merge import github as merge_github

REPO = "infinito-nexus/core"
SHA = "a" * 40
BASE_SHA = "b" * 40
MERGE_SHA = "d" * 40
RUN_ID = 111


def base(ref):
    return {"ref": ref, "repo": {"full_name": REPO, "default_branch": "main"}}


def pull_request(**overrides):
    pr = {
        "number": 7,
        "state": "open",
        "draft": False,
        "mergeable": None,
        "head": {"sha": SHA, "ref": "feature/x", "repo": {"full_name": REPO}},
        "base": base("main"),
    }
    pr.update(overrides)
    return pr


class FakeGh:
    """
    Args:
        failed: names of the failed steps of run ``RUN_ID``.
        prs: pull requests associated with ``SHA``.
        behind_by: base commits ``SHA`` lacks.
        reads: successive answers of ``GET pulls/7`` once the merge was
            requested.
        update_fails: whether ``PUT pulls/7/update-branch`` is refused.
        before: the answer of ``GET pulls/7`` until then.
    """

    def __init__(
        self,
        failed=(MAIN_MERGED_STEP,),
        prs=None,
        behind_by=3,
        reads=(),
        update_fails=False,
        before=None,
    ):
        self.failed = [{"name": name} for name in failed]
        self.prs = [pull_request()] if prs is None else prs
        self.behind_by = behind_by
        self.reads = list(reads)
        self.update_fails = update_fails
        self.before = pull_request() if before is None else before
        self.calls = []

    def updates(self):
        return [call for call in self.calls if "PUT" in call]

    def __call__(self, args):
        self.calls.append(list(args))
        if args[1] == "--paginate":
            route = args[2].split("?")[0]
            found = {
                f"repos/{REPO}/actions/runs/{RUN_ID}/jobs": self.failed,
                f"repos/{REPO}/commits/{SHA}/pulls": self.prs,
            }[route]
            return "\n".join(json.dumps(item) for item in found).encode()
        if args[1].startswith(f"repos/{REPO}/compare/") and args[1].endswith(SHA):
            return json.dumps({"behind_by": self.behind_by, "base": BASE_SHA}).encode()
        if args[1] == f"repos/{REPO}/pulls/7":
            found = self.reads.pop(0) if self.updates() else self.before
            return json.dumps(found).encode()
        if args[3] == f"repos/{REPO}/pulls/7/update-branch":
            if self.update_fails:
                raise subprocess.CalledProcessError(1, args, stderr=b"HTTP 422")
            return b"{}"
        raise AssertionError(f"unexpected call {args}")


def inspect(gh):
    return branch_main.inspect(gh, REPO, SHA, RUN_ID)


def update(gh):
    with patch.object(branch_github.time, "sleep"):
        return branch_main.update(gh, REPO, 7, SHA)


class TestInspect(unittest.TestCase):
    def test_a_lagging_same_repo_pull_request_is_updated(self):
        verdict = inspect(FakeGh())
        self.assertEqual(
            (verdict.action, verdict.pr["number"], verdict.base_sha),
            (branch_main.UPDATE, 7, BASE_SHA),
        )

    def test_a_run_failing_on_another_step_is_skipped_before_any_pr_read(self):
        gh = FakeGh(failed=("🧪 Run the tests",))
        self.assertEqual(inspect(gh).action, branch_main.SKIP)
        self.assertEqual(len(gh.calls), 1)

    def test_a_head_that_already_holds_its_base_is_skipped(self):
        self.assertEqual(inspect(FakeGh(behind_by=0)).action, branch_main.SKIP)

    def test_a_head_no_open_pull_request_carries_is_skipped(self):
        self.assertEqual(inspect(FakeGh(prs=[])).action, branch_main.SKIP)

    def test_a_draft_only_gets_the_manual_comment(self):
        verdict = inspect(FakeGh(prs=[pull_request(draft=True)]))
        self.assertEqual(verdict.action, branch_main.MANUAL)

    def test_a_fork_only_gets_the_manual_comment(self):
        fork = pull_request(
            head={"sha": SHA, "ref": "main", "repo": {"full_name": "someone/core"}}
        )
        self.assertEqual(inspect(FakeGh(prs=[fork])).action, branch_main.MANUAL)

    def test_a_deleted_fork_only_gets_the_manual_comment(self):
        gone = pull_request(head={"sha": SHA, "ref": "main", "repo": None})
        self.assertEqual(inspect(FakeGh(prs=[gone])).action, branch_main.MANUAL)

    def test_a_pull_request_retargeted_off_the_default_branch_is_not_updated(self):
        retargeted = pull_request(base=base("writer/branch"))
        self.assertEqual(inspect(FakeGh(prs=[retargeted])).action, branch_main.MANUAL)


def moved(**overrides):
    return pull_request(head={"sha": MERGE_SHA, "repo": None}, **overrides)


class TestUpdate(unittest.TestCase):
    def test_an_accepted_merge_pins_the_failed_head(self):
        gh = FakeGh(reads=[moved()])
        update(gh)
        (call,) = gh.updates()
        self.assertIn(f"expected_head_sha={SHA}", call)

    def test_a_pull_request_retargeted_after_the_verdict_is_not_merged(self):
        gh = FakeGh(before=pull_request(base=base("writer/branch")), reads=[moved()])
        self.assertEqual(update(gh), branch_main.STALE)
        self.assertEqual(gh.updates(), [])

    def test_an_accepted_merge_is_merged_once_the_head_moved(self):
        gh = FakeGh(reads=[pull_request(), moved()])
        self.assertEqual(update(gh), branch_main.MERGED)

    def test_an_accepted_merge_that_never_lands_asks_for_a_manual_merge(self):
        gh = FakeGh(reads=[pull_request()] * POLL_ATTEMPTS)
        self.assertEqual(update(gh), branch_main.MANUAL)

    def test_a_pull_request_closed_after_an_accepted_merge_is_stale(self):
        gh = FakeGh(reads=[pull_request(state="closed")])
        self.assertEqual(update(gh), branch_main.STALE)

    def test_an_unmergeable_pull_request_is_a_conflict_once_github_computed_it(self):
        reads = [pull_request(), pull_request(mergeable=False)]
        gh = FakeGh(reads=reads, update_fails=True)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(update(gh), branch_main.CONFLICT)

    def test_a_head_that_moved_meanwhile_is_stale(self):
        moved = pull_request(mergeable=False, head={"sha": "c" * 40, "repo": None})
        gh = FakeGh(reads=[moved], update_fails=True)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(update(gh), branch_main.STALE)

    def test_a_refusal_of_a_mergeable_pull_request_asks_for_a_manual_merge(self):
        gh = FakeGh(reads=[pull_request(mergeable=True)], update_fails=True)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(update(gh), branch_main.MANUAL)


class TestMain(unittest.TestCase):
    def run_main(self, gh, *argv):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "github_output"
            output.touch()
            args = ["--repo", REPO, *argv, "--output", str(output)]
            with (
                patch.object(merge_github, "run_gh", gh),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                code = branch_main.main(args)
            with output.open(encoding="utf-8") as handle:
                return code, handle.read()

    def inspect_main(self, gh):
        return self.run_main(gh, "inspect", "--sha", SHA, "--run-id", str(RUN_ID))

    def update_main(self, gh):
        return self.run_main(gh, "update", "--pr", "7", "--sha", SHA)

    def test_an_update_verdict_hands_the_pull_request_on(self):
        code, outputs = self.inspect_main(FakeGh())
        self.assertEqual(
            (code, outputs),
            (
                0,
                f"action=update\npr=7\nsha={SHA}\nbase_ref=main\nbase_sha={BASE_SHA}\n",
            ),
        )

    def test_a_skip_verdict_hands_nothing_on(self):
        self.assertEqual(self.inspect_main(FakeGh(behind_by=0)), (0, "action=skip\n"))

    def test_a_manual_verdict_asks_for_the_manual_comment(self):
        code, outputs = self.inspect_main(FakeGh(prs=[pull_request(draft=True)]))
        self.assertEqual(code, 0)
        self.assertTrue(outputs.startswith("action=manual\n"))
        self.assertTrue(outputs.endswith("kind=manual\n"))

    def test_an_unexplained_refusal_comments_and_fails_the_job(self):
        gh = FakeGh(reads=[pull_request(mergeable=True)], update_fails=True)
        self.assertEqual(self.update_main(gh), (1, "kind=manual\n"))

    def test_an_accepted_merge_that_never_lands_comments_and_fails_the_job(self):
        gh = FakeGh(reads=[pull_request()] * POLL_ATTEMPTS)
        with patch.object(branch_github, "POLL_WAIT_SECONDS", 0):
            self.assertEqual(self.update_main(gh), (1, "kind=manual\n"))

    def test_a_stale_head_neither_comments_nor_fails(self):
        moved = pull_request(mergeable=False, head={"sha": "c" * 40, "repo": None})
        gh = FakeGh(reads=[moved], update_fails=True)
        self.assertEqual(self.update_main(gh), (0, ""))

    def test_the_comment_command_writes_the_sticky_comment_of_its_kind(self):
        argv = ["--repo", REPO, "comment", "--pr", "7", "--kind", branch_main.MANUAL]
        argv += ["--base-ref", "main", "--base-sha", BASE_SHA]
        with (
            patch.object(branch_github, "upsert_comment", autospec=True) as upsert,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(branch_main.main(argv), 0)
        upsert.assert_called_once_with(
            merge_github.run_gh,
            REPO,
            7,
            branch_github.MARKER,
            branch_main.BODIES[branch_main.MANUAL].format(ref="main", sha=BASE_SHA),
        )

    def test_a_short_sha_is_rejected_before_any_call(self):
        gh = FakeGh()
        argv = ["--repo", REPO, "update", "--pr", "7", "--sha", "abc1234"]
        with (
            self.assertRaises(SystemExit),
            patch.object(merge_github, "run_gh", gh),
            redirect_stderr(io.StringIO()),
        ):
            branch_main.main([*argv, "--output", "unused"])
        self.assertEqual(gh.calls, [])


if __name__ == "__main__":
    unittest.main()
