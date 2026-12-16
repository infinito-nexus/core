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


if __name__ == "__main__":
    unittest.main()
