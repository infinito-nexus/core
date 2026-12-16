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
TAG = "v17.0.1"


def _yaml(path: Path):
    return load_yaml_str(read_text(str(path)))


class TestUpdateScript(RepositoryCase, unittest.TestCase):
    def _bump(self, root: Path) -> None:
        (job,) = _yaml(root / UPDATE)["jobs"].values()
        script = job["steps"][-1]["run"]
        edits = [line for line in script.splitlines() if line.startswith("sed -i")]
        subprocess.run(
            ["bash", "-euo", "pipefail", "-c", "\n".join(edits)],
            cwd=root,
            env={**os.environ, "tag": TAG, "commit": OTHER_COMMIT},
            check=True,
        )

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


if __name__ == "__main__":
    unittest.main()
