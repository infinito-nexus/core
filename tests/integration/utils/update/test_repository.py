from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.update.repository import release_contains

_ISOLATED_GIT = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


class TestReleaseContains(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        upstream = Path(tmp.name) / "upstream"
        upstream.mkdir()
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            **_ISOLATED_GIT,
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        self._git(upstream, "init", "--quiet")
        self.released = self._commit(upstream, "released")
        self._git(upstream, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
        self.unreleased = self._commit(upstream, "after the release")
        self.url = upstream.as_uri()

    def _git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def _commit(self, repo: Path, message: str) -> str:
        self._git(repo, "commit", "--quiet", "--allow-empty", "-m", message)
        return self._git(repo, "rev-parse", "HEAD")

    def _contains(self, sha: str, tag: str) -> bool:
        with unittest.mock.patch.dict(os.environ, _ISOLATED_GIT):
            return release_contains(self.url, sha, tag)

    def test_a_commit_the_release_carries_is_contained(self) -> None:
        self.assertTrue(self._contains(self.released, "v1.0.0"))

    def test_a_commit_after_the_release_is_not_contained(self) -> None:
        self.assertFalse(self._contains(self.unreleased, "v1.0.0"))

    def test_a_missing_tag_proves_nothing(self) -> None:
        self.assertFalse(self._contains(self.released, "v9.9.9"))


if __name__ == "__main__":
    unittest.main()
