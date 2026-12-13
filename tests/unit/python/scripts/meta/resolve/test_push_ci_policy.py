from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

POLICY = PROJECT_ROOT / "scripts" / "meta" / "resolve" / "push_ci_policy.sh"
FIXTURES = Path(__file__).parent / "fixtures"
STRIPPED = ("CI_RUN_ON_MAIN", "CI_RUN_ON_BRANCH_PUSH")
BRANCH = "refs/heads/feature/push-policy"
MAIN = "refs/heads/main"


class TestPushCiPolicy(unittest.TestCase):
    def _decide(
        self,
        ref: str,
        *,
        open_prs: int = 0,
        created: bool = False,
        sha_in_main: bool = False,
        **variables: str,
    ) -> dict[str, str]:
        """Run the policy and return the outputs it wrote.

        Args:
            ref: the pushed ``GITHUB_REF``.
            open_prs: open pull requests the ``gh`` stub reports.
            created: whether the push created the branch.
            sha_in_main: whether the pushed commit is already in ``origin/main``.
            variables: repository variables such as ``CI_RUN_ON_MAIN``.

        Returns:
            The ``key=value`` pairs written to ``GITHUB_OUTPUT``.
        """
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            shutil.copy(FIXTURES / "gh.sh", tmp / "gh")
            shutil.copy(FIXTURES / "git.sh", tmp / "git")
            output = tmp / "github_output"
            output.touch()
            env = {k: v for k, v in os.environ.items() if k not in STRIPPED}
            env.update(
                BASH_ENV="",
                PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}",
                GITHUB_OUTPUT=str(output),
                GITHUB_EVENT_CREATED="true" if created else "false",
                GITHUB_SHA="0123456789abcdef",
                GITHUB_REF=ref,
                GH_TOKEN="stub",
                GITHUB_REPOSITORY="acme/core",
                OPEN_PR_COUNT=str(open_prs),
                SHA_IN_MAIN="true" if sha_in_main else "false",
                **variables,
            )
            proc = subprocess.run(
                [str(POLICY)],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return dict(
                line.split("=", 1) for line in read_text(str(output)).splitlines()
            )

    def _assert_skipped(self, outputs: dict[str, str], reason: str) -> None:
        self.assertEqual(outputs["should_run"], "false")
        self.assertEqual(outputs["skip_reason"], reason)

    def test_branch_push_without_the_variable_skips(self) -> None:
        self._assert_skipped(
            self._decide(BRANCH), "branch-push-gated-by-ci-run-on-branch-push"
        )

    def test_branch_push_with_any_value_but_true_skips(self) -> None:
        for value in ("false", "", "TRUE", "1"):
            with self.subTest(value=value):
                self._assert_skipped(
                    self._decide(BRANCH, CI_RUN_ON_BRANCH_PUSH=value),
                    "branch-push-gated-by-ci-run-on-branch-push",
                )

    def test_branch_push_with_true_runs(self) -> None:
        outputs = self._decide(BRANCH, CI_RUN_ON_BRANCH_PUSH="true")
        self.assertEqual(outputs["should_run"], "true")
        self.assertEqual(outputs["skip_reason"], "not-a-branch-creation")

    def test_open_gate_still_skips_a_branch_created_from_main(self) -> None:
        self._assert_skipped(
            self._decide(
                BRANCH, created=True, sha_in_main=True, CI_RUN_ON_BRANCH_PUSH="true"
            ),
            "branch-created-from-commit-already-in-main",
        )

    def test_open_gate_runs_a_branch_created_from_new_work(self) -> None:
        outputs = self._decide(BRANCH, created=True, CI_RUN_ON_BRANCH_PUSH="true")
        self.assertEqual(outputs["should_run"], "true")
        self.assertEqual(
            outputs["skip_reason"], "branch-created-from-commit-not-in-main"
        )

    def test_open_pr_skip_wins_over_the_branch_gate(self) -> None:
        for variables in ({}, {"CI_RUN_ON_BRANCH_PUSH": "true"}):
            with self.subTest(variables=variables):
                self._assert_skipped(
                    self._decide(BRANCH, open_prs=1, **variables),
                    "pr-ci-covers-this-push",
                )

    def test_main_ignores_the_branch_gate(self) -> None:
        self._assert_skipped(
            self._decide(MAIN, CI_RUN_ON_BRANCH_PUSH="true"),
            "main-push-gated-by-ci-run-on-main",
        )

    def test_main_runs_when_its_own_gate_is_open(self) -> None:
        outputs = self._decide(MAIN, CI_RUN_ON_MAIN="true")
        self.assertEqual(outputs["should_run"], "true")
        self.assertEqual(outputs["skip_reason"], "not-a-branch-creation")


if __name__ == "__main__":
    unittest.main()
