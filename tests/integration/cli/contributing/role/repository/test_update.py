from __future__ import annotations

import hashlib
import os
import subprocess
import unittest
from pathlib import Path

from cli.contributing.role.repository.render import caller_sha256
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    OTHER_COMMIT,
    SYSTEM_SERVICE,
    RepositoryCase,
    manifest,
)
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str

WORKFLOWS = Path(".github", "workflows")
CALLER = WORKFLOWS / "verify.yml"
UPDATE = WORKFLOWS / "update.yml"
RELEASE = WORKFLOWS / "release.yml"
PIN = Path(".github", "scripts", "pin.sh")
TAG = "v17.0.1"
GH = """#!/usr/bin/env bash
echo "$1 $2" >>"$GH_LOG"
case "$1 $2" in
"pr view") echo PR_1 ;;
"api graphql") exit "$AUTO_MERGE" ;;
esac
"""


def _yaml(path: Path):
    return load_yaml_str(read_text(str(path)))


class TestUpdateScript(RepositoryCase, unittest.TestCase):
    def _bump(self, root: Path) -> None:
        subprocess.run(
            ["bash", str(root / PIN), TAG, OTHER_COMMIT],
            cwd=root.parent,
            env=dict(os.environ),
            check=True,
        )

    def test_every_rendered_script_parses(self):
        root = self.render(manifest(SYSTEM_SERVICE))
        scripts = sorted((root / PIN.parent).iterdir())
        self.assertTrue(scripts)
        for script in scripts:
            with self.subTest(script=script.name):
                subprocess.run(["bash", "-n", str(script)], check=True)

    def test_every_workflow_step_runs_one_rendered_script(self):
        root = self.render(manifest(SYSTEM_SERVICE))
        for workflow in (UPDATE, RELEASE):
            with self.subTest(workflow=workflow.name):
                (job,) = _yaml(root / workflow)["jobs"].values()
                runs = [step["run"] for step in job["steps"] if "run" in step]
                self.assertEqual(
                    [True] * len(runs),
                    [
                        len(run.splitlines()) == 1
                        and run.split()[0] == "bash"
                        and (root / run.split()[1]).is_file()
                        for run in runs
                    ],
                )
                self.assertTrue(runs)

    def test_a_bump_yields_the_caller_core_renders_for_the_new_release(self):
        parsed = manifest(SYSTEM_SERVICE)
        root = self.render(parsed)
        self._bump(root)
        self.assertEqual(
            (
                caller_sha256(TAG, OTHER_COMMIT, parsed.role),
                {**SYSTEM_SERVICE["core"], "version": TAG, "commit": OTHER_COMMIT},
            ),
            (
                hashlib.sha256(
                    read_text(str(root / CALLER)).encode("utf-8")
                ).hexdigest(),
                _yaml(root / "infinito.yml")["core"],
            ),
        )


class TestUpdatePullRequest(RepositoryCase, unittest.TestCase):
    def _git(self, folder: Path, *args: str) -> str:
        done = subprocess.run(
            ["git", *args],
            cwd=folder,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        )
        return done.stdout

    def _update(self, auto_merge: int) -> int:
        root = self.render(manifest(SYSTEM_SERVICE))
        core, self.origin, tools = (
            root.parent / name for name in ("core", "origin", "tools")
        )
        for folder in (core, self.origin, tools):
            folder.mkdir()
        gh = tools / "gh"
        gh.write_text(GH, encoding="utf-8")
        gh.chmod(0o755)
        self.log = tools / "log"
        self.env = {
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "GH_TOKEN": "unused",
            "GH_LOG": str(self.log),
            "AUTO_MERGE": str(auto_merge),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.file://{core}.insteadOf",
            "GIT_CONFIG_VALUE_0": SYSTEM_SERVICE["core"]["repository"],
            **dict.fromkeys(("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"), "test"),
            **dict.fromkeys(("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"), "test@test"),
        }
        self._git(core, "init")
        self._git(core, "commit", "--allow-empty", "-m", "release")
        self._git(core, "tag", TAG)
        self._git(self.origin, "init", "--bare")
        self._git(root, "init")
        self._git(root, "add", ".")
        self._git(root, "commit", "-m", "role")
        self._git(root, "remote", "add", "origin", str(self.origin))
        script = root / PIN.with_name("update.sh")
        return subprocess.run(
            ["bash", str(script)], env=self.env, check=False, capture_output=True
        ).returncode

    def _assert_asked_only(self) -> None:
        self.assertIn(f"update/infinito-{TAG}", self._git(self.origin, "branch"))
        self.assertEqual(
            ["pr create", "pr view", "api graphql"],
            read_text(str(self.log)).split("\n")[:-1],
        )

    def test_a_new_release_opens_a_pull_request_that_merges_itself_later(self):
        self.assertEqual(self._update(auto_merge=0), 0)
        self._assert_asked_only()

    def test_a_refused_auto_merge_is_red_and_merges_nothing(self):
        self.assertEqual(self._update(auto_merge=1), 1)
        self._assert_asked_only()


if __name__ == "__main__":
    unittest.main()
