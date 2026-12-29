from __future__ import annotations

import unittest

from tests.integration.scripts.github.runner._sysctl import Outcome, run_with_sysctl
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "runner" / "raise_sysctl_floors.sh"
RUNNER_VARS = PROJECT_ROOT / "roles" / "svc-runner" / ROLE_FILE_VARS_MAIN
INSTANCES_KEY = "fs.inotify.max_user_instances"


def runner_floors() -> dict[str, str]:
    """
    Returns:
        RUNNER_SYSCTL_PARAMETERS of svc-runner as strings.
    """
    parameters = load_yaml_any(str(RUNNER_VARS))["RUNNER_SYSCTL_PARAMETERS"]
    return {key: str(value) for key, value in parameters.items()}


HOSTED_IMAGE = {
    "fs.inotify.max_user_instances": "1280",
    "fs.inotify.max_user_watches": "655360",
    "fs.inotify.max_queued_events": "16384",
    "vm.max_map_count": "262144",
}


def run(current: dict[str, str], vars_text: str | None = None) -> Outcome:
    """Args:
        current: what ``sysctl -n`` reports per key.
        vars_text: vars file content, None for the real svc-runner vars.

    Returns:
        The finished process, every sudo call and every sysctl write.
    """
    return run_with_sysctl(
        SCRIPT, RUNNER_VARS if vars_text is None else vars_text, current
    )


class TestRaiseSysctlFloors(unittest.TestCase):
    def test_hosted_image_values_below_the_floor_are_raised_to_it(self) -> None:
        floors = runner_floors()
        done, calls, writes = run(HOSTED_IMAGE)
        self.assertEqual(done.returncode, 0, done.stderr)
        expected = [
            f"{key}={floor}"
            for key, floor in floors.items()
            if int(HOSTED_IMAGE[key]) < int(floor)
        ]
        self.assertIn(f"{INSTANCES_KEY}={floors[INSTANCES_KEY]}", expected)
        self.assertEqual(writes, expected)
        self.assertEqual(calls, [f"sysctl -w {entry}" for entry in expected])

    def test_values_at_or_above_the_floor_are_never_lowered(self) -> None:
        floors = runner_floors()
        higher = {key: str(int(floor) * 2) for key, floor in floors.items()}
        done, calls, writes = run(higher)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, [])
        self.assertEqual(writes, [])
        self.assertEqual(
            done.stdout.splitlines(),
            [
                f"{key}={higher[key]} already meets the floor {floor}"
                for key, floor in floors.items()
            ],
        )

    def test_non_numeric_floor_fails_loudly_without_writing(self) -> None:
        done, calls, _ = run(
            {INSTANCES_KEY: "128"},
            f"RUNNER_SYSCTL_PARAMETERS:\n  {INSTANCES_KEY}: lots\n",
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("must be a non-negative integer", done.stderr)
        self.assertEqual(calls, [])

    def test_empty_parameters_fail_loudly(self) -> None:
        done, calls, _ = run({}, "RUNNER_SYSCTL_PARAMETERS: {}\n")
        self.assertEqual(done.returncode, 1)
        self.assertIn("is empty", done.stderr)
        self.assertEqual(calls, [])

    def test_unreadable_kernel_key_fails_loudly(self) -> None:
        done, calls, _ = run({}, f"RUNNER_SYSCTL_PARAMETERS:\n  {INSTANCES_KEY}: 8\n")
        self.assertEqual(done.returncode, 1)
        self.assertIn("not a single integer", done.stderr)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
