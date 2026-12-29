# covers: scripts/meta/resolve/diff/priority_roles.sh cli/meta/roles/applications/resolution/priority/__main__.py
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

SCRIPTS = Path("scripts/meta/resolve")
SCRIPT = SCRIPTS / "diff" / "priority_roles.sh"


class TestPriorityRoles(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name)
        self.repo = base / "repo"
        self.origin = base / "origin.git"
        self.env = {
            "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(base),
            "PYTHONPATH": str(PROJECT_ROOT),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "a",
            "GIT_AUTHOR_EMAIL": "a@example.com",
            "GIT_COMMITTER_NAME": "a",
            "GIT_COMMITTER_EMAIL": "a@example.com",
        }
        for name in ("baseline_remote.sh", "diff/priority_roles.sh"):
            target = self.repo / SCRIPTS / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(PROJECT_ROOT / SCRIPTS / name, target)
        self._git("init", "--quiet", "--initial-branch=main")
        self._role("web-app-old")
        self._commit("Release version 1.0.0", tag="v1.0.0")
        subprocess.run(
            ["git", "clone", "--quiet", "--bare", str(self.repo), str(self.origin)],
            env=self.env,
            check=True,
        )
        self._git("remote", "add", "origin", str(self.origin))

    def _git(self, *arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=self.repo, env=self.env, check=True)

    def _role(self, name: str) -> None:
        path = self.repo / "roles" / name / ROLE_FILE_VARS_MAIN
        path.parent.mkdir(parents=True)
        path.write_text(f"application_id: {name}\n", encoding="utf-8")

    def _commit(self, subject: str, *, tag: str | None = None) -> None:
        self._git("add", ".")
        self._git("commit", "--quiet", "--allow-empty", "--message", subject)
        if tag:
            self._git("tag", "--annotate", tag, "--message", subject)

    def _resolve(self, since_release: str, listed: str = "") -> list[str]:
        done = subprocess.run(
            ["bash", str(SCRIPT), listed],
            cwd=self.repo,
            env={**self.env, "SINCE_RELEASE": since_release},
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.split()

    def _push(self) -> None:
        self._git("push", "--quiet", "origin", "main")

    def test_a_release_push_leads_with_what_came_since_the_last_release(self) -> None:
        self._role("web-app-new")
        self._commit("feat: a new role")
        for tag in (None, "v1.1.0"):
            with self.subTest(tag=tag):
                self._commit("Release version 1.1.0", tag=tag)
                self._push()
                self.assertEqual(self._resolve("true"), ["web-app-new"])
                self.assertEqual(self._resolve("true", "web-app-old"), [])
                self.assertEqual(self._resolve("false"), [])

    def test_a_branch_is_compared_with_main(self) -> None:
        self._role("web-app-merged")
        self._commit("feat: merged before")
        self._push()
        self._role("web-app-new")
        self._commit("feat: on the branch")
        self.assertEqual(self._resolve("false"), ["web-app-new"])


if __name__ == "__main__":
    unittest.main()
