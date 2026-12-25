from __future__ import annotations

import subprocess
import unittest

from utils.github.branch_name import FORMS, broken_rule

from . import PROJECT_ROOT

EXEMPT_BRANCHES = {"main", "master", "HEAD"}


def current_branch() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip() or None


class TestBranchName(unittest.TestCase):
    """Fail when the checked-out branch violates the branch-naming policy."""

    def test_current_branch_name_is_valid(self):
        branch = current_branch()
        if branch is None or branch in EXEMPT_BRANCHES:
            self.skipTest(f"branch {branch!r} is exempt or unavailable")

        self.assertIsNone(
            broken_rule(branch),
            msg=(
                f"Branch '{branch}' violates the naming policy in "
                "docs/contributing/artefact/git/branch.md.\n"
                "Allowed forms: "
                + ", ".join(f"{form.form} ({form.example})" for form in FORMS)
            ),
        )


if __name__ == "__main__":
    unittest.main()
