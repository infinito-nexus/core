# covers: roles/sys-svc-compose/tasks/03_repository.yml
"""A second deploy updates a clone whatever kind of ref the first one pinned.

ansible-core 2.21.6 to 2.22.1 crashes on a shallow clone that came from a branch
and has a detached HEAD: https://github.com/ansible/ansible/issues/87881.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any
from utils.git_refspec import git_refspec

from . import PROJECT_ROOT

STEPS = PROJECT_ROOT / "roles/sys-svc-compose/tasks/03_repository.yml"


def _git(repository: Path, *words: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *words],
        cwd=repository,
        env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _steps_up_to_the_pull() -> list[dict]:
    """Returns:
    The shipped steps after the path is set, up to the pull, without retries and handlers.
    """
    steps = []
    for task in load_yaml_any(str(STEPS))[1:]:
        steps.append({k: v for k, v in task.items() if k not in ("notify", "retries")})
        if "git" in task:
            return steps
    raise AssertionError(f"{STEPS} pulls no repository")


class Upstream:
    def __init__(self, root: Path) -> None:
        self.path = root / "upstream"
        self.path.mkdir()
        _git(self.path, "init", "--initial-branch=main")
        for tag in ("v1", "v2", ""):
            _git(self.path, "commit", "--allow-empty", "-m", tag or "newer")
            if tag:
                _git(self.path, "tag", tag)
        self.refs = {
            "tag v1": ("v1", "tag"),
            "tag v2": ("v2", "tag"),
            "branch": ("main", "branch"),
            "commit": (_git(self.path, "rev-parse", "v2"), "commit"),
        }

    def commit(self, name: str) -> str:
        return _git(self.path, "rev-parse", f"{self.refs[name][0]}^{{commit}}")


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestDetachedClone(unittest.TestCase):
    def test_every_change_of_the_pinned_ref_reaches_the_clone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            upstream = Upstream(root)
            for number, names in enumerate(
                (
                    ("tag v1", "tag v1", "tag v2"),
                    ("tag v1", "branch", "branch"),
                    ("branch", "tag v2", "tag v2"),
                    ("branch", "commit", "commit"),
                    ("commit", "commit", "tag v1"),
                )
            ):
                clone = root / f"clone-{number}"
                for deploy, name in enumerate(names):
                    with self.subTest(names=names, deploy=deploy):
                        base = root / f"run-{number}-{deploy}"
                        base.mkdir()
                        ref, kind = upstream.refs[name]
                        run = play_with_fake_container(
                            base,
                            Path("/bin/true"),
                            _steps_up_to_the_pull(),
                            {
                                "application_id": "web-app-taiga",
                                "ansible_become": False,
                                "playbook_dir": str(PROJECT_ROOT),
                                "compose_repository_path": str(clone),
                                "compose_repository_url": f"file://{upstream.path}",
                                "compose_repository_ref": ref,
                                "COMPOSE_REPOSITORY_REFSPEC": git_refspec(ref, kind),
                            },
                        )

                        self.assertEqual(run["rc"], 0, run["output"])
                        self.assertEqual(
                            _git(clone, "rev-parse", "HEAD"), upstream.commit(name)
                        )


if __name__ == "__main__":
    unittest.main()
