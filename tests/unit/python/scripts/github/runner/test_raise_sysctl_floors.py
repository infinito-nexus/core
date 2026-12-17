from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "call-test-deploy.yml"
RUNNER_VARS_REL = f"roles/svc-runner/{ROLE_FILE_VARS_MAIN}"
RUNNER_VARS = PROJECT_ROOT / RUNNER_VARS_REL
INSTANCES_KEY = "fs.inotify.max_user_instances"
HOSTED_IMAGE_INSTANCES = 1280


def runner_floors() -> dict[str, str]:
    """
    Returns:
        RUNNER_SYSCTL_PARAMETERS of svc-runner as strings.
    """
    parameters = load_yaml_any(str(RUNNER_VARS))["RUNNER_SYSCTL_PARAMETERS"]
    return {key: str(value) for key, value in parameters.items()}


class TestRaiseSysctlFloors(unittest.TestCase):
    def test_runner_floor_exceeds_the_hosted_image_inotify_instances(self) -> None:
        self.assertGreater(int(runner_floors()[INSTANCES_KEY]), HOSTED_IMAGE_INSTANCES)


class TestWorkflowWiring(unittest.TestCase):
    def test_floor_step_is_act_gated_and_precedes_every_deploy_step(self) -> None:
        workflow = load_yaml(str(WORKFLOW))
        steps = next(
            job["steps"]
            for job in workflow["jobs"].values()
            if any(
                "raise_sysctl_floors.sh" in str(step.get("run", ""))
                for step in job.get("steps", [])
            )
        )
        runs = [str(step.get("run", "")) for step in steps]
        index = next(i for i, cmd in enumerate(runs) if "raise_sysctl_floors.sh" in cmd)
        self.assertEqual(
            runs[index],
            f"./scripts/github/runner/raise_sysctl_floors.sh {RUNNER_VARS_REL}",
        )
        self.assertEqual(steps[index].get("if"), "${{ !env.ACT }}")
        deploys = [
            i
            for i, cmd in enumerate(runs)
            if "scripts/tests/deploy/job/entry.sh" in cmd
        ]
        self.assertEqual(len(deploys), 2, runs)
        self.assertLess(index, min(deploys))


if __name__ == "__main__":
    unittest.main()
