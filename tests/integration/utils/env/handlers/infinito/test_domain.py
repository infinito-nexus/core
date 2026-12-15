from __future__ import annotations

import importlib
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from utils.env.handlers.infinito import domain as handler

_unit = importlib.import_module(
    "tests.unit.python.utils.env.handlers.infinito.test_domain"
)

DOMAIN = _unit.DOMAIN
_apply = _unit._apply

_GIT = [
    "git",
    "-c",
    "user.name=t",
    "-c",
    "user.email=t@t",
    "-c",
    "commit.gpgSign=false",
]


def _git(repo: Path, *args: str) -> None:
    subprocess.run([*_GIT, "-C", str(repo), *args], check=True, capture_output=True)


def _repository(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    return repo


def _worktree(repo: Path, branch: str) -> Path:
    path = repo.parent / "worktree"
    _git(repo, "worktree", "add", "-q", "-b", branch, str(path))
    return path


class TestDomain(unittest.TestCase):
    def test_primary_checkout_is_main(self) -> None:
        with TemporaryDirectory() as td:
            self.assertEqual(_apply(_repository(Path(td))), DOMAIN)

    def test_worktree_is_its_normalised_branch(self) -> None:
        with TemporaryDirectory() as td:
            worktree = _worktree(_repository(Path(td)), "Feature/Store_I18n.v2")

            self.assertEqual(_apply(worktree), "feature-store_i18n-v2.infinito.test")

    def test_branch_too_long_for_a_dns_label_fails(self) -> None:
        with TemporaryDirectory() as td:
            worktree = _worktree(_repository(Path(td)), "a" * 64)

            with self.assertRaises(SystemExit):
                _apply(worktree)

    def test_stale_caller_value_is_replaced_but_ci_runs_keep_the_default(
        self,
    ) -> None:
        with TemporaryDirectory() as td:
            worktree = _worktree(_repository(Path(td)), "feature/x")

            with patch.dict(os.environ, {handler.KEY: "infinito.test"}):
                self.assertEqual(_apply(worktree), "feature-x.infinito.test")
            self.assertIsNone(_apply(worktree, on_gha=True))
            self.assertIsNone(_apply(worktree, on_act=True))


if __name__ == "__main__":
    unittest.main()
