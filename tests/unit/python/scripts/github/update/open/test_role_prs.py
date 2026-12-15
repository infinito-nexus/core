from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "update" / "open" / "role_prs.sh"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class RolePrsFixture:
    """A repo with two changed roles beside a store file, and role_prs.sh next to a pr.sh stub.

    Args:
        tmp: directory that holds the repo and the scripts.
    """

    def __init__(self, tmp: str) -> None:
        root = Path(tmp)
        self.repo, scripts = root / "repo", root / "scripts"
        scripts.mkdir()
        shutil.copy2(SCRIPT, scripts / "role_prs.sh")
        shutil.copy2(FIXTURES / "pr.sh", scripts / "pr.sh")
        self.hook = FIXTURES / "hook.sh"
        self.script, self.log = scripts / "role_prs.sh", root / "pr.log"
        inherited = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env = {
            **inherited,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "PR_LOG": str(self.log),
            "GH_TOKEN": "unused",
            "UPDATE_BRANCH_PREFIX": "update/models",
            "UPDATE_COMMIT_MESSAGE": "update",
            "UPDATE_PR_TITLE": "update",
            "UPDATE_PR_BODY": "update",
        }
        for role in ("a", "b", "store"):
            (self.repo / "roles" / role).mkdir(parents=True)
        for path in ("roles/a/pin", "roles/b/pin", "roles/store/floor.txt"):
            (self.repo / path).write_text("1\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git(
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "-qm",
            "init",
        )
        for path in ("roles/a/pin", "roles/b/pin"):
            (self.repo / path).write_text("2\n")

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", *args], cwd=self.repo, env=self.env, capture_output=True, check=True
        )

    def run(self, hook: bool) -> list[str]:
        env = {**self.env, **({"UPDATE_ENTRY_HOOK": str(self.hook)} if hook else {})}
        result = subprocess.run(
            ["bash", str(self.script), "roles"],
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        return read_text(str(self.log)).splitlines() if self.log.is_file() else []


class TestEntryHook(unittest.TestCase):
    def test_every_path_the_hook_prints_joins_each_role_pr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            calls = RolePrsFixture(tmp).run(hook=True)
        self.assertEqual(
            calls,
            [
                "roles/a roles/store/floor.txt|roles/a/pin roles/store/floor.txt ",
                "roles/b roles/store/floor.txt|roles/b/pin roles/store/floor.txt ",
            ],
        )

    def test_negative_control_without_a_hook_each_pr_holds_its_role_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            calls = RolePrsFixture(tmp).run(hook=False)
        self.assertEqual(calls, ["roles/a|roles/a/pin ", "roles/b|roles/b/pin "])


if __name__ == "__main__":
    unittest.main()
