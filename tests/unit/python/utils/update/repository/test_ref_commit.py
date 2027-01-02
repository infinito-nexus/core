# covers: meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import tempfile
import unittest
import unittest.mock
from pathlib import Path
from typing import TYPE_CHECKING

from utils.update import repository as module
from utils.update.repository import apply_updates

from .test_repository import TAG_REPO, _find, _LsRemote, _write_role

if TYPE_CHECKING:
    import subprocess

OLD_COMMIT = "a" * 40
NEW_COMMIT = "b" * 40
UNBOUND_TAG = f"app:\n  repository: {TAG_REPO}\n  ref: v1.0.0\n  ref_kind: tag\n"
BOUND_TAG = UNBOUND_TAG + f"  ref_commit: {OLD_COMMIT}\n"


class _PeeledLsRemote(_LsRemote):
    def __init__(
        self, tags: dict[str, list[str]], peeled: dict[str, dict[str, str]]
    ) -> None:
        super().__init__(tags=tags)
        self.peeled = peeled

    def __call__(self, argv: list[str], **kwargs) -> subprocess.CompletedProcess:
        done = super().__call__(argv, **kwargs)
        if argv[2] == "--tags":
            done.stdout += "".join(
                f"{commit}\trefs/tags/{tag}^{{}}\n"
                for tag, commit in self.peeled.get(argv[3], {}).items()
            )
        return done


def _ls_remote() -> _PeeledLsRemote:
    return _PeeledLsRemote(
        tags={TAG_REPO: ["v1.0.0", "v1.2.0"]},
        peeled={TAG_REPO: {"v1.2.0": NEW_COMMIT}},
    )


def _on_disk(config: Path) -> str:
    with config.open(encoding="utf-8") as handle:
        return handle.read()


class TestCommitBoundTags(unittest.TestCase):
    def test_a_bumped_tag_carries_its_peeled_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _write_role(Path(tmpdir), BOUND_TAG)

            updates = _find(Path(tmpdir), _ls_remote())

            self.assertEqual(
                [(u.latest, u.commit) for u in updates], [("v1.2.0", NEW_COMMIT)]
            )
            self.assertEqual(apply_updates(updates), [config])
            self.assertEqual(
                _on_disk(config),
                f"app:\n  repository: {TAG_REPO}\n  ref: v1.2.0\n  ref_kind: tag\n"
                f"  ref_commit: {NEW_COMMIT}\n",
            )

    def test_an_unbound_tag_moves_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_role(Path(tmpdir), UNBOUND_TAG)
            ls_remote = _ls_remote()

            updates = _find(Path(tmpdir), ls_remote)

            self.assertEqual(
                [(u.latest, u.commit) for u in updates], [("v1.2.0", None)]
            )
            self.assertEqual(ls_remote.calls, [("--tags", TAG_REPO)])

    def test_a_bound_tag_whose_commit_cannot_be_read_stays(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _write_role(Path(tmpdir), BOUND_TAG)
            listed = {"v1.0.0": OLD_COMMIT, "v1.2.0": NEW_COMMIT}

            with unittest.mock.patch.object(
                module, "git_ls_remote_tag_commits", side_effect=[listed, {}]
            ) as lookup:
                updates = _find(Path(tmpdir), _ls_remote())

            self.assertEqual(lookup.call_count, 2)
            self.assertEqual(updates, [])
            self.assertEqual(apply_updates(updates), [])
            self.assertEqual(_on_disk(config), BOUND_TAG)


if __name__ == "__main__":
    unittest.main()
