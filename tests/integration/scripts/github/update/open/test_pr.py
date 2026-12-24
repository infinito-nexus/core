from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from cli.contributing.update.label import ROLLING, UPDATE
from cli.contributing.update.label.__main__ import LEVEL_OF_NAME
from utils.cache.files import PROJECT_ROOT, read_text
from utils.update import rolling

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "update" / "open" / "pr.sh"
PINNED_FILE = "pin.txt"
GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${GH_STUB_LOG}"
if [[ "$1 $2" == "pr list" ]]; then
	printf '7\\t%s\\t%s\\n' "${GH_STUB_CROSS_REPO}" "${GH_STUB_BRANCH}"
fi
"""


class UpdatePrFixture:
    """A throwaway repo with one pending pin bump and a ``gh`` that lists one open PR.

    Args:
        tmp: directory that holds the repo and the ``gh`` stub.
    """

    def __init__(self, tmp: str) -> None:
        self.repo = Path(tmp) / "repo"
        self.repo.mkdir()
        stub_dir = Path(tmp) / "bin"
        stub_dir.mkdir()
        stub = stub_dir / "gh"
        stub.write_text(GH_STUB)
        stub.chmod(0o755)
        self.gh_log = Path(tmp) / "gh.log"
        inherited = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env = {
            **inherited,
            "PATH": f"{stub_dir}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(PROJECT_ROOT),
            "GH_STUB_LOG": str(self.gh_log),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ALLOW_PROTOCOL": "file",
            "GH_TOKEN": "unused",
            "UPDATE_BRANCH_PREFIX": "update/pins",
            "UPDATE_BRANCH_SUFFIX": "20260101",
            "UPDATE_BASE_BRANCH": "main",
            "UPDATE_COMMIT_MESSAGE": "update: bump",
            "UPDATE_PR_TITLE": "update: bump",
            "UPDATE_PR_BODY": "bump",
            "UPDATE_PINS": rolling.FIXED,
        }
        self.git("init", "-b", "main")
        self.git("remote", "add", "origin", "https://github.com/acme/widgets.git")
        (self.repo / PINNED_FILE).write_text("1.0\n")
        self.git("add", "-A")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-m",
            "init",
        )
        (self.repo / PINNED_FILE).write_text("1.1\n")

    def git(self, *args: str, stdin: str | None = None) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.repo,
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def fingerprint(self) -> str:
        blob = self.git("hash-object", PINNED_FILE)
        return self.git("hash-object", "--stdin", stdin=f"{blob}\t{PINNED_FILE}\n")

    def open_pr(
        self, open_branch: str, cross_repo: bool = False
    ) -> subprocess.CompletedProcess:
        """Run the script while ``gh`` lists one open PR.

        Args:
            open_branch: head branch name of that PR.
            cross_repo: whether that PR comes from a fork.
        """
        return subprocess.run(
            ["bash", str(SCRIPT)],
            cwd=self.repo,
            env={
                **self.env,
                "GH_STUB_BRANCH": open_branch,
                "GH_STUB_CROSS_REPO": str(cross_repo).lower(),
            },
            capture_output=True,
            text=True,
            check=False,
        )


class TestUpdatePrDedupe(unittest.TestCase):
    def test_edited_branch_of_the_same_proposal_is_a_labelled_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = UpdatePrFixture(tmp)
            branch = f"update/pins-20251231-{fixture.fingerprint()[:7]}"
            result = fixture.open_pr(branch)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Open PR #7 already carries this exact change", result.stdout)
            self.assertNotIn("Pushing change to branch", result.stdout)
            level = re.search(r"^Update level: (\w+)$", result.stdout, re.MULTILINE)
            self.assertIsNotNone(level, result.stdout)
            self.assertIn(
                "api --method POST repos/acme/widgets/issues/7/labels"
                f" -f labels[]={UPDATE.name}"
                f" -f labels[]={LEVEL_OF_NAME[level.group(1)].name}",
                read_text(str(fixture.gh_log)).splitlines(),
            )

    def test_a_rolling_run_labels_rolling_instead_of_a_level(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = UpdatePrFixture(tmp)
            fixture.env["UPDATE_PINS"] = rolling.ROLLING
            branch = f"update/pins-rolling-20251231-{fixture.fingerprint()[:7]}"
            result = fixture.open_pr(branch)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(
                "api --method POST repos/acme/widgets/issues/7/labels"
                f" -f labels[]={UPDATE.name}"
                f" -f labels[]={ROLLING.name}",
                read_text(str(fixture.gh_log)).splitlines(),
            )

    def test_a_proposal_of_the_other_mode_is_not_a_duplicate(self) -> None:
        cases = (
            (rolling.FIXED, "update/pins-rolling-20251231", "update/pins-20260101"),
            (rolling.ROLLING, "update/pins-20251231", "update/pins-rolling-20260101"),
        )
        for pins, open_branch, pushed_branch in cases:
            with self.subTest(pins=pins), tempfile.TemporaryDirectory() as tmp:
                fixture = UpdatePrFixture(tmp)
                fixture.env["UPDATE_PINS"] = pins
                suffix = fixture.fingerprint()[:7]
                result = fixture.open_pr(f"{open_branch}-{suffix}")
                self.assertNotIn("already carries this exact change", result.stdout)
                self.assertIn(
                    f"Pushing change to branch {pushed_branch}-{suffix}", result.stdout
                )

    def test_a_rolling_run_looks_for_duplicates_in_its_own_scope_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = UpdatePrFixture(tmp)
            fixture.env["UPDATE_PINS"] = rolling.ROLLING
            fixture.env["UPDATE_DEDUPE_PREFIX"] = "update/pins-web-app-x-"
            fixture.open_pr("update/pins-rolling-web-app-x-20251231-0000000")
            listing = next(
                line
                for line in read_text(str(fixture.gh_log)).splitlines()
                if line.startswith("pr list") and "--state open" in line
            )
            self.assertIn('startswith("update/pins-rolling-web-app-x-")', listing)

    def test_a_missing_or_unknown_mode_aborts_before_any_commit(self) -> None:
        for pins in (None, "nightly"):
            with self.subTest(pins=pins), tempfile.TemporaryDirectory() as tmp:
                fixture = UpdatePrFixture(tmp)
                fixture.env.pop("UPDATE_PINS")
                if pins is not None:
                    fixture.env["UPDATE_PINS"] = pins
                result = fixture.open_pr("update/pins-20251231-0000000")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("UPDATE_PINS", result.stderr)
                self.assertEqual(fixture.git("rev-list", "--count", "HEAD"), "1")

    def test_fork_branch_with_the_same_suffix_is_not_a_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = UpdatePrFixture(tmp)
            suffix = fixture.fingerprint()[:7]
            result = fixture.open_pr(f"update/pins-20251231-{suffix}", cross_repo=True)
            self.assertNotIn("already carries this exact change", result.stdout)
            self.assertIn(
                f"Pushing change to branch update/pins-20260101-{suffix}",
                result.stdout,
            )

    def test_branch_of_another_proposal_is_not_a_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = UpdatePrFixture(tmp)
            result = fixture.open_pr("update/pins-20251231-0000000")
            self.assertNotIn("already carries this exact change", result.stdout)
            self.assertIn(
                f"Pushing change to branch update/pins-20260101-{fixture.fingerprint()[:7]}",
                result.stdout,
            )


if __name__ == "__main__":
    unittest.main()
