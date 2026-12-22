from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.annotations.message import warning
from utils.cache.hosts import role_dirs
from utils.models.checks import (
    MAX_AGE_DAYS,
    SECONDS_PER_DAY,
    pin_ages,
    pin_files,
    stale,
)
from utils.roles.mapping import ROLE_FILE_META_MODELS, ROLE_FILE_META_NETWORKS

from . import PROJECT_ROOT

OLD_MANIFEST = f"roles/svc-a/{ROLE_FILE_META_MODELS}"


def _tracked(root: Path) -> bool:
    try:
        subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=root,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def _git(repo: Path, argv: list[str], epoch: int) -> None:
    stamp = f"@{epoch} +0000"
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(repo),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.org",
        "GIT_COMMITTER_NAME": "fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.org",
        "GIT_AUTHOR_DATE": stamp,
        "GIT_COMMITTER_DATE": stamp,
    }
    subprocess.run(["git", *argv], cwd=repo, env=env, capture_output=True, check=True)


def _commit(repo: Path, path: str, text: str, epoch: int) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text, encoding="utf-8")
    _git(repo, ["add", path], epoch)
    _git(repo, ["commit", "-q", "-m", path], epoch)


class TestModelPinAge(unittest.TestCase):
    def test_pins_older_than_the_window_are_warned_about(self) -> None:
        if not _tracked(PROJECT_ROOT):
            self.skipTest("the checkout carries no git history to blame")
        ages = pin_ages(PROJECT_ROOT, pin_files(role_dirs()), int(time.time()))
        self.assertTrue(ages, "no pin line of any manifest or networks file was blamed")
        for age in stale(ages, MAX_AGE_DAYS):
            warning(
                f"{age.key} pin is {age.days} days old, past {MAX_AGE_DAYS}",
                title="Model pin age",
                file=age.path,
                line=age.line,
            )

    def test_negative_control_91_days_warns_and_89_days_does_not(self) -> None:
        now = int(time.time())
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, ["init", "-q"], now)
            _commit(
                repo,
                OLD_MANIFEST,
                "m:\n  kind: remote\n  model: openai/fixture\n",
                now - 91 * SECONDS_PER_DAY,
            )
            _commit(
                repo,
                f"roles/svc-a/{ROLE_FILE_META_NETWORKS}",
                f'cache:\n  artefacts:\n    f:\n      revision: "{"a" * 40}"\n',
                now - 89 * SECONDS_PER_DAY,
            )
            untracked = repo / "roles" / "svc-b" / ROLE_FILE_META_MODELS
            untracked.parent.mkdir(parents=True)
            untracked.write_text(
                "m:\n  kind: remote\n  model: openai/new\n", encoding="utf-8"
            )
            roles = [repo / "roles" / "svc-a", repo / "roles" / "svc-b"]
            ages = pin_ages(repo, pin_files(roles), now)
        self.assertEqual(
            [(age.path, age.key) for age in stale(ages, MAX_AGE_DAYS)],
            [(OLD_MANIFEST, "model")],
        )
        self.assertEqual(sorted(age.key for age in ages), ["model", "revision"])


if __name__ == "__main__":
    unittest.main()
