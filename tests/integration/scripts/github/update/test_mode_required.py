from __future__ import annotations

import os
import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

SHIMS = ("image_versions.sh", "repository_refs.sh", "version_sources.sh")
CALLED = tuple(f"scripts/github/update/{name}" for name in (*SHIMS, "open/pr.sh"))


class TestUpdaterShimsRequireTheMode(unittest.TestCase):
    def test_a_shim_run_without_update_pins_aborts_naming_the_key(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "UPDATE_PINS"}
        for shim in SHIMS:
            with self.subTest(shim=shim):
                result = subprocess.run(
                    [
                        "bash",
                        str(PROJECT_ROOT / "scripts" / "github" / "update" / shim),
                        "--dry-run",
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("UPDATE_PINS", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_every_workflow_step_that_calls_one_sets_update_pins(self) -> None:
        calls = 0
        for path in sorted((PROJECT_ROOT / ".github" / "workflows").glob("*.yml")):
            workflow = load_yaml(path)
            for name, job in workflow["jobs"].items():
                for step in job.get("steps", []):
                    if not any(script in step.get("run", "") for script in CALLED):
                        continue
                    calls += 1
                    scopes = (workflow, job, step)
                    with self.subTest(workflow=path.name, job=name, step=step["name"]):
                        self.assertTrue(
                            any("UPDATE_PINS" in s.get("env", {}) for s in scopes)
                        )
        self.assertGreater(calls, 0)


if __name__ == "__main__":
    unittest.main()
