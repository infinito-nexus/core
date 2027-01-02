from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from cli.meta.roles.design import (
    BASE_PATHS,
    SPEC_FILE,
    DesignCommit,
    GitError,
    RoleFacts,
    collect_facts,
    repository_root,
    state_of,
)
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def _isolate_git(case: unittest.TestCase) -> None:
    """Detach git from the surrounding repository and user for one test.

    Inside a git hook the environment carries ``GIT_DIR`` and ``GIT_INDEX_FILE``
    of the repository being committed, which would redirect every git call of
    the test into that repository. A global ``commit.gpgsign`` would make the
    fixture commits wait for a signing key.

    Args:
        case: Test whose environment is replaced until its cleanup runs.
    """
    scoped = subprocess.run(
        ["git", "rev-parse", "--local-env-vars"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    env = {key: value for key, value in os.environ.items() if key not in scoped}
    env.update(GIT_IDENTITY, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    patcher = patch.dict(os.environ, env, clear=True)
    patcher.start()
    case.addCleanup(patcher.stop)


class TestCollectFacts(unittest.TestCase):
    ROLE: ClassVar[str] = "web-app-demo"
    SPEC: ClassVar[str] = f"roles/{ROLE}/{SPEC_FILE}"
    README: ClassVar[str] = f"roles/{ROLE}/README.md"
    BASE: ClassVar[str] = BASE_PATHS[-1]
    EPOCH: ClassVar[int] = 1_700_000_000

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        _isolate_git(self)
        self._git("init", "--quiet", "-b", "main")
        self._declare(self.ROLE, "1.0.0")
        self._write(self.BASE, "BASE = 1\n")
        self._commit("add the role", self.EPOCH)

    def _git(self, *args: str, **env: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def _write(self, path: str, content: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def _declare(self, role: str, version: str) -> None:
        dump_yaml(
            self.root / "roles" / role / ROLE_FILE_META_SERVICES,
            {
                role.removeprefix("web-app-"): {
                    "version": version,
                    "lifecycle": "beta",
                },
                "design": {"enabled": True},
            },
        )

    @staticmethod
    def _dated(timestamp: int) -> dict[str, str]:
        date = f"{timestamp} +0000"
        return {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}

    def _commit(self, message: str, timestamp: int) -> str:
        self._git("add", "--all")
        self._git("commit", "--quiet", "--message", message, **self._dated(timestamp))
        return self._git("rev-parse", "HEAD")

    def _design(self, timestamp: int) -> str:
        self._write(self.SPEC, "// design spec\n")
        return self._commit("design pass", timestamp)

    def _move_spec(self, rework: str) -> None:
        former = self.root / f"roles/{self.ROLE}/files/{Path(SPEC_FILE).name}"
        text = "// design spec\n" * 9
        self._write(str(former), text)
        self._commit("design pass", self.EPOCH + 60)
        former.unlink()
        self._write(self.SPEC, text + rework)
        self._commit("move the spec", self.EPOCH + 120)

    def _move_base(self, timestamp: int) -> None:
        self._write(self.BASE, "BASE = 2\n")
        self._commit("move the design base", timestamp)

    def _facts_of(self, role: str) -> RoleFacts:
        return next(facts for facts in collect_facts(self.root) if facts.role == role)

    def _facts(self) -> RoleFacts:
        return self._facts_of(self.ROLE)

    def _index(self) -> bytes:
        with (self.root / ".git" / "index").open("rb") as handle:
            return handle.read()

    def test_state_follows_the_role_history(self) -> None:
        states = [state_of(self._facts())]
        self._design(self.EPOCH + 60)
        states.append(state_of(self._facts()))
        self._move_base(self.EPOCH + 120)
        self._declare(self.ROLE, "2.0.0")
        states.append(state_of(self._facts()))
        self.assertEqual(states, ["new", "current", "stale"])

    def test_untracked_spec_is_in_review(self) -> None:
        self._write(self.SPEC, "// design spec\n")
        self.assertTrue(self._facts().in_review)

    def test_untracked_spec_is_in_review_when_git_hides_untracked_files(self) -> None:
        self._git("config", "status.showUntrackedFiles", "no")
        self._write(self.SPEC, "// design spec\n")
        self.assertTrue(self._facts().in_review)

    def test_modified_spec_is_in_review(self) -> None:
        self._design(self.EPOCH + 60)
        self._write(self.SPEC, "// reworked design spec\n")
        self.assertTrue(self._facts().in_review)

    def test_committed_spec_is_not_in_review(self) -> None:
        self._design(self.EPOCH + 60)
        self.assertFalse(self._facts().in_review)

    def test_designed_is_the_last_commit_of_the_spec(self) -> None:
        sha = self._design(self.EPOCH + 60)
        self._write(self.README, "# Demo\n")
        self._commit("document the role", self.EPOCH + 120)
        self.assertEqual(
            self._facts().designed, DesignCommit(sha=sha, timestamp=self.EPOCH + 60)
        )

    def test_a_commit_that_only_moves_the_spec_is_no_design_pass(self) -> None:
        self._move_spec("")
        self.assertEqual(self._facts().designed.timestamp, self.EPOCH + 60)

    def test_a_commit_that_moves_and_reworks_the_spec_is_a_design_pass(self) -> None:
        self._move_spec("// one more check\n")
        self.assertEqual(self._facts().designed.timestamp, self.EPOCH + 120)

    def test_removed_spec_counts_as_never_designed(self) -> None:
        self._design(self.EPOCH + 60)
        (self.root / self.SPEC).unlink()
        self._commit("drop the design spec", self.EPOCH + 120)
        self.assertIsNone(self._facts().designed)

    def test_base_commit_after_the_design_pass_is_a_base_change(self) -> None:
        self._design(self.EPOCH + 60)
        self._move_base(self.EPOCH + 120)
        self.assertTrue(self._facts().base_changed)

    def test_base_commit_before_the_design_pass_is_no_base_change(self) -> None:
        self._move_base(self.EPOCH + 60)
        self._design(self.EPOCH + 120)
        self.assertFalse(self._facts().base_changed)

    def test_base_commit_in_the_second_of_the_design_pass_is_a_base_change(
        self,
    ) -> None:
        self._design(self.EPOCH + 60)
        self._move_base(self.EPOCH + 60)
        self.assertTrue(self._facts().base_changed)

    def test_version_bump_since_the_design_pass_is_measured(self) -> None:
        self._design(self.EPOCH + 60)
        self._declare(self.ROLE, "3.1.0")
        facts = self._facts()
        self.assertEqual(
            (facts.designed_version, facts.current_version, facts.version_gap),
            ("1.0.0", "3.1.0", (2, 1, 0)),
        )

    def test_commit_times_span_the_role_history(self) -> None:
        self._write(self.README, "# Demo\n")
        self._commit("document the role", self.EPOCH + 60)
        facts = self._facts()
        self.assertEqual((facts.created, facts.changed), (self.EPOCH, self.EPOCH + 60))

    def test_commit_outside_the_role_keeps_its_change_time(self) -> None:
        self._move_base(self.EPOCH + 60)
        self.assertEqual(self._facts().changed, self.EPOCH)

    def test_role_without_commit_has_no_commit_times(self) -> None:
        self._declare("web-app-draft", "1.0.0")
        draft = self._facts_of("web-app-draft")
        self.assertEqual((draft.created, draft.changed), (None, None))

    def test_oldest_commit_is_found_behind_a_merge_of_parallel_histories(self) -> None:
        self._git("checkout", "--quiet", "-b", "side")
        self._declare("web-app-twin", "1.0.0")
        self._commit("add the twin role on the side branch", self.EPOCH + 60)
        self._git("checkout", "--quiet", "main")
        self._declare("web-app-twin", "1.0.0")
        self._commit("add the twin role on main", self.EPOCH + 120)
        self._git(
            "merge",
            "--quiet",
            "--no-ff",
            "--message",
            "merge the side branch",
            "side",
            **self._dated(self.EPOCH + 180),
        )
        self.assertEqual(self._facts_of("web-app-twin").created, self.EPOCH + 60)

    def test_collecting_facts_leaves_the_index_untouched(self) -> None:
        self._design(self.EPOCH + 60)
        os.utime(self.root / self.SPEC, (self.EPOCH, self.EPOCH))
        index = self._index()
        self._facts()
        self.assertEqual(self._index(), index)


class TestRepositoryRoot(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        _isolate_git(self)

    def test_subdirectory_resolves_to_the_work_tree_root(self) -> None:
        subprocess.run(
            ["git", "init", "--quiet", "-b", "main"],
            cwd=self.root,
            capture_output=True,
            check=True,
        )
        nested = self.root / "roles" / "web-app-demo"
        nested.mkdir(parents=True)
        self.assertEqual(repository_root(nested), self.root)

    def test_directory_outside_a_work_tree_raises_git_error(self) -> None:
        ceiling = {"GIT_CEILING_DIRECTORIES": str(self.root.parent)}
        with patch.dict(os.environ, ceiling), self.assertRaises(GitError):
            repository_root(self.root)

    def test_missing_git_binary_raises_git_error(self) -> None:
        with (
            patch(
                "cli.meta.roles.design.subprocess.run",
                side_effect=FileNotFoundError("git"),
            ),
            self.assertRaises(GitError),
        ):
            repository_root(self.root)


if __name__ == "__main__":
    unittest.main()
