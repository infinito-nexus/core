from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "call-test-deploy.yml"
MIN_SIZE_GB = "75"


class TestWorkflowWiring(unittest.TestCase):
    def test_spare_disk_step_is_act_gated_and_runs_before_swap_and_relocation(
        self,
    ) -> None:
        workflow = load_yaml(str(WORKFLOW))
        steps = next(
            job["steps"]
            for job in workflow["jobs"].values()
            if any(
                "mount_spare_disk.sh" in str(step.get("run", ""))
                for step in job.get("steps", [])
            )
        )
        runs = [str(step.get("run", "")) for step in steps]
        index = next(i for i, cmd in enumerate(runs) if "mount_spare_disk.sh" in cmd)
        self.assertEqual(
            runs[index],
            f"./scripts/github/runner/mount_spare_disk.sh /mnt {MIN_SIZE_GB}",
        )
        self.assertEqual(steps[index].get("if"), "${{ !env.ACT }}")
        swap = next(i for i, cmd in enumerate(runs) if "enlarge_swap.sh" in cmd)
        relocate = next(
            i for i, cmd in enumerate(runs) if "relocate_docker_dataroot.sh" in cmd
        )
        self.assertLess(index, relocate)
        self.assertLess(relocate, swap)
        self.assertEqual(
            runs[relocate], "./scripts/github/runner/relocate_docker_dataroot.sh 75"
        )
        self.assertEqual(steps[relocate].get("if"), "${{ !env.ACT }}")


if __name__ == "__main__":
    unittest.main()
