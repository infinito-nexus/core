# covers: cli/contributing/update/land/__main__.py cli/contributing/update/branch/github.py cli/contributing/update/merge/github.py
from __future__ import annotations

import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import cli.contributing.update.land.__main__ as land_main
from cli.contributing.update.merge import github as merge_github

REPO = "infinito-nexus/core"
SHA = "a" * 40


class FakeGh:
    """
    Args:
        base: the branch pull request 7 targets when it is read.
        refused: whether ``PUT pulls/7/merge`` is refused.
    """

    def __init__(self, base="main", refused=False):
        self.base = base
        self.refused = refused
        self.merges = []

    def __call__(self, args):
        if args == ["api", f"repos/{REPO}/pulls/7"]:
            base = {"ref": self.base, "repo": {"default_branch": "main"}}
            return json.dumps({"number": 7, "base": base}).encode()
        self.merges.append(list(args))
        if self.refused:
            raise subprocess.CalledProcessError(1, args, stderr=b"HTTP 405")
        return b"{}"


class TestMain(unittest.TestCase):
    def run_main(self, gh):
        """
        Returns:
            the exit code and what the command wrote to stderr.
        """
        stderr = io.StringIO()
        argv = ["--repo", REPO, "--pr", "7", "--sha", SHA]
        with (
            patch.object(merge_github, "run_gh", gh),
            redirect_stdout(io.StringIO()),
            redirect_stderr(stderr),
        ):
            return land_main.main(argv), stderr.getvalue()

    def test_a_pull_request_against_the_default_branch_merges_at_its_head(self):
        gh = FakeGh()
        self.assertEqual(self.run_main(gh), (0, ""))
        (call,) = gh.merges
        self.assertEqual(
            call[:4], ["api", "--method", "PUT", f"repos/{REPO}/pulls/7/merge"]
        )
        self.assertIn(f"sha={SHA}", call)

    def test_a_pull_request_retargeted_after_the_gate_is_not_merged(self):
        gh = FakeGh(base="writer/branch")
        self.assertEqual(self.run_main(gh)[0], 1)
        self.assertEqual(gh.merges, [])

    def test_a_refused_merge_fails_and_names_the_reason(self):
        code, stderr = self.run_main(FakeGh(refused=True))
        self.assertEqual(code, 1)
        self.assertIn("HTTP 405", stderr)


if __name__ == "__main__":
    unittest.main()
