from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT, read_text

if TYPE_CHECKING:
    from collections.abc import Mapping

POLICY = PROJECT_ROOT / "scripts" / "meta" / "resolve" / "push_ci_policy.sh"
FIXTURES = Path(__file__).parent / "fixtures"
STRIPPED = ("CI_RUN_ON_MAIN", "CI_RUN_ON_BRANCH_PUSH")
BRANCH = "refs/heads/feature/push-policy"
MAIN = "refs/heads/main"
QUIET = {"OPEN_PR_COUNT": "0", "GITHUB_EVENT_CREATED": "false", "SHA_IN_MAIN": "false"}
CREATED_FROM_MAIN = {**QUIET, "GITHUB_EVENT_CREATED": "true", "SHA_IN_MAIN": "true"}
CREATED_FROM_NEW_WORK = {**QUIET, "GITHUB_EVENT_CREATED": "true"}
OPEN_PR = {**QUIET, "OPEN_PR_COUNT": "1"}
BRANCH_GATE_OPEN = {"CI_RUN_ON_BRANCH_PUSH": "true"}


class TestPushCiPolicy(unittest.TestCase):
    def _decide(self, ref: str, push: Mapping[str, str]) -> dict[str, str]:
        """
        Args:
            ref: the pushed ``GITHUB_REF``.
            push: ``OPEN_PR_COUNT`` and ``SHA_IN_MAIN`` for the ``gh`` and
                ``git`` stubs, ``GITHUB_EVENT_CREATED``, and the repository
                variables such as ``CI_RUN_ON_MAIN``.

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
                GITHUB_SHA="0123456789abcdef",
                GITHUB_REF=ref,
                GH_TOKEN="stub",
                GITHUB_REPOSITORY="acme/core",
                **push,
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
            self._decide(BRANCH, QUIET), "branch-push-gated-by-ci-run-on-branch-push"
        )

    def test_branch_push_with_any_value_but_true_skips(self) -> None:
        for value in ("false", "", "TRUE", "1"):
            with self.subTest(value=value):
                self._assert_skipped(
                    self._decide(BRANCH, {**QUIET, "CI_RUN_ON_BRANCH_PUSH": value}),
                    "branch-push-gated-by-ci-run-on-branch-push",
                )

    def test_branch_push_with_true_runs(self) -> None:
        outputs = self._decide(BRANCH, {**QUIET, **BRANCH_GATE_OPEN})
        self.assertEqual(outputs["should_run"], "true")
        self.assertEqual(outputs["skip_reason"], "not-a-branch-creation")

    def test_open_gate_still_skips_a_branch_created_from_main(self) -> None:
        self._assert_skipped(
            self._decide(BRANCH, {**CREATED_FROM_MAIN, **BRANCH_GATE_OPEN}),
            "branch-created-from-commit-already-in-main",
        )

    def test_open_gate_runs_a_branch_created_from_new_work(self) -> None:
        outputs = self._decide(BRANCH, {**CREATED_FROM_NEW_WORK, **BRANCH_GATE_OPEN})
        self.assertEqual(outputs["should_run"], "true")
        self.assertEqual(
            outputs["skip_reason"], "branch-created-from-commit-not-in-main"
        )

    def test_open_pr_skip_wins_over_the_branch_gate(self) -> None:
        for push in (OPEN_PR, {**OPEN_PR, **BRANCH_GATE_OPEN}):
            with self.subTest(push=push):
                self._assert_skipped(
                    self._decide(BRANCH, push), "pr-ci-covers-this-push"
                )

    def test_main_ignores_the_branch_gate(self) -> None:
        self._assert_skipped(
            self._decide(MAIN, {**QUIET, **BRANCH_GATE_OPEN}),
            "main-push-gated-by-ci-run-on-main",
        )

    def test_main_runs_when_its_own_gate_is_open(self) -> None:
        outputs = self._decide(MAIN, {**QUIET, "CI_RUN_ON_MAIN": "true"})
        self.assertEqual(outputs["should_run"], "true")
        self.assertEqual(outputs["skip_reason"], "not-a-branch-creation")


if __name__ == "__main__":
    unittest.main()
