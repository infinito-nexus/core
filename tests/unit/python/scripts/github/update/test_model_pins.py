from __future__ import annotations

import os
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "cron-update.yml"
SHIM = "bash scripts/github/update/model/pins.sh"
OPEN = "bash scripts/github/update/open/role_prs.sh roles"


def _steps() -> list[dict]:
    jobs = load_yaml_str(read_text(str(WORKFLOW)))["jobs"]
    return jobs["update-model-pins"]["steps"]


class TestModelPinsJob(unittest.TestCase):
    def test_every_run_is_one_line_calling_an_existing_script(self) -> None:
        for step in _steps():
            run = step.get("run")
            if run is None:
                continue
            with self.subTest(step=step["name"]):
                self.assertNotIn("\n", run.strip())
                self.assertTrue((PROJECT_ROOT / run.split()[1]).is_file())

    def test_plan_pr_breaking_pr_then_the_gate_in_that_order(self) -> None:
        runs = [step.get("run", "") for step in _steps()]
        order = [
            runs.index(SHIM),
            runs.index(OPEN),
            runs.index(f"{SHIM} --breaking"),
            len(runs) - 1 - runs[::-1].index(OPEN),
            runs.index(f"{SHIM} --gate"),
        ]
        self.assertEqual(order, sorted(order))
        self.assertEqual(runs[-1], f"{SHIM} --gate")

    def test_both_prs_carry_the_store_floor_hook_and_differ_in_branch(self) -> None:
        opened = [step["env"] for step in _steps() if step.get("run") == OPEN]
        self.assertEqual(len(opened), 2)
        for env in opened:
            hook = PROJECT_ROOT / env["UPDATE_ENTRY_HOOK"]
            self.assertTrue(os.access(hook, os.X_OK), hook)
        prefixes = [env["UPDATE_BRANCH_PREFIX"] for env in opened]
        self.assertFalse(prefixes[1].startswith(f"{prefixes[0]}-"))
        self.assertIn("!", opened[1]["UPDATE_PR_TITLE"])


if __name__ == "__main__":
    unittest.main()
