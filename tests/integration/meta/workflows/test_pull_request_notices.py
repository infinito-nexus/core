# covers: .github/workflows/entry-pr-change-conflict-notice.yml .github/workflows/entry-pr-open-branch-name.yml
from __future__ import annotations

import unittest
from typing import Any

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
NOTICES = ("entry-pr-change-conflict-notice.yml", "entry-pr-open-branch-name.yml")
DEFAULT_BRANCH = "${{ github.event.repository.default_branch }}"


def issues(document: Any) -> list[str]:
    """
    Args:
        document: a parsed workflow that runs with the rights of the base.

    Returns:
        one line per job that may write more than the pull request, per
        checkout of something else than the default branch, per checkout that
        keeps its token and per ``run`` line that holds an expression.
    """
    found: list[str] = []
    if document.get("permissions") != {}:
        found.append("the workflow grants rights to every job")
    for name, job in document["jobs"].items():
        written = {
            right for right, level in job["permissions"].items() if level == "write"
        }
        if written - {"pull-requests"}:
            found.append(f"{name}: rights")
        for step in job["steps"]:
            options = step.get("with") or {}
            if str(step.get("uses", "")).startswith("actions/checkout@"):
                if options.get("ref") != DEFAULT_BRANCH:
                    found.append(f"{name}: checkout ref")
                if options.get("persist-credentials") is not False:
                    found.append(f"{name}: checkout token")
            if "${{" in str(step.get("run", "")):
                found.append(f"{name}: expression in run")
    return found


class TestPullRequestNotices(unittest.TestCase):
    def test_no_notice_runs_code_or_text_of_a_stranger(self):
        for name in NOTICES:
            with self.subTest(workflow=name):
                self.assertEqual(issues(load_yaml_any(WORKFLOWS / name)), [])


if __name__ == "__main__":
    unittest.main()
