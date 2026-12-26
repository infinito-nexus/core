# covers: roles/sys-svc-compose/tasks/04_files.yml
from __future__ import annotations

import unittest

from tests.utils.ansible_assert import evaluate
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = load_yaml_any(
    str(PROJECT_ROOT / "roles/sys-svc-compose/tasks/04_files.yml"),
)
(MARKER,) = [task for task in TASKS if task.get("register") == "compose_up_marker"]
RENDERED = [
    task
    for task in TASKS
    if "stack_host_template" in task and "compose-up" in task["notify"]
]


def _marks(changed: str | None, mode: str) -> bool:
    """
    Args:
        changed: the registered name of the one task that changed a file, or None.
        mode: the value of compose_mode.
    """
    results = {
        task["register"]: {"changed": task["register"] == changed} for task in RENDERED
    }
    return all(
        evaluate(condition, {"compose_mode": mode, **results})
        for condition in MARKER["when"]
    )


class TestComposeUpPending(unittest.TestCase):
    def test_every_file_that_needs_a_restart_leaves_the_marker(self) -> None:
        for task in RENDERED:
            with self.subTest(task["name"]):
                self.assertTrue(_marks(task["register"], "compose"))

    def test_an_unchanged_instance_gets_no_marker(self) -> None:
        self.assertFalse(_marks(None, "compose"))

    def test_a_swarm_gets_no_marker(self) -> None:
        for task in RENDERED:
            with self.subTest(task["name"]):
                self.assertFalse(_marks(task["register"], "swarm"))


if __name__ == "__main__":
    unittest.main()
