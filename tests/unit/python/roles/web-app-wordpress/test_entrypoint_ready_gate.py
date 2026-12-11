from __future__ import annotations

import copy
import unittest

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

TASK_FILE = PROJECT_ROOT / "roles/web-app-wordpress/tasks/07_manager_ops.yml"


def _shell(task: dict) -> str:
    return str(task.get("shell") or task.get("ansible.builtin.shell") or "")


def _is_health_gate(task: dict) -> bool:
    return (
        "State.Health.Status" in _shell(task)
        and "WORDPRESS_CONTAINER_ADDRESS" in _shell(task)
        and "'healthy'" in str(task.get("until", ""))
        and "failed_when" not in task
    )


def _is_entrypoint_probe(task: dict) -> bool:
    return _shell(task).strip().endswith("cat /proc/1/comm") and "'apache2'" in str(
        task.get("until", "")
    )


def _first_container_exec(tasks: list[dict]) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if (
            "container exec" in _shell(task)
            and not _is_entrypoint_probe(task)
        )
        or "02_install.yml" in str(task.get("include_tasks", ""))
    )


def gate_precedes_container_work(tasks: list[dict]) -> bool:
    """Tell whether the health gate runs before any work inside the container.

    Args:
        tasks: the task list of ``07_manager_ops.yml``.

    Returns:
        True when a health gate exists and comes before the first
        ``container exec`` or the include of ``02_install.yml``.
    """
    gates = [index for index, task in enumerate(tasks) if _is_health_gate(task)]
    return bool(gates) and gates[0] < _first_container_exec(tasks)


def _core_sync(tasks: list[dict]) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if "utils/core/sync.yml" in str(task.get("include_tasks", ""))
    )


def core_sync_precedes_gate(tasks: list[dict]) -> bool:
    gate = next(index for index, task in enumerate(tasks) if _is_health_gate(task))
    return _core_sync(tasks) < gate


class TestEntrypointReadyGate(unittest.TestCase):
    def setUp(self):
        self.tasks = load_yaml_any(str(TASK_FILE), default_if_missing=[])

    def test_the_health_gate_precedes_every_container_exec(self):
        self.assertTrue(gate_precedes_container_work(self.tasks))

    def test_the_core_repair_precedes_the_health_gate(self):
        self.assertTrue(core_sync_precedes_gate(self.tasks))

    def test_a_core_repair_after_the_gate_is_detected(self):
        tasks = copy.deepcopy(self.tasks)
        tasks.append(tasks.pop(_core_sync(tasks)))
        self.assertFalse(core_sync_precedes_gate(tasks))

    def test_a_missing_gate_is_detected(self):
        tasks = [task for task in self.tasks if not _is_health_gate(task)]
        self.assertFalse(gate_precedes_container_work(tasks))

    def test_a_gate_after_the_first_exec_is_detected(self):
        tasks = copy.deepcopy(self.tasks)
        gate = next(index for index, task in enumerate(tasks) if _is_health_gate(task))
        moved = tasks.pop(gate)
        tasks.insert(_first_container_exec(tasks) + 1, moved)
        self.assertFalse(gate_precedes_container_work(tasks))

    def test_a_gate_that_swallows_the_timeout_is_detected(self):
        tasks = copy.deepcopy(self.tasks)
        gate = next(index for index, task in enumerate(tasks) if _is_health_gate(task))
        tasks[gate]["failed_when"] = False
        self.assertFalse(gate_precedes_container_work(tasks))


if __name__ == "__main__":
    unittest.main()
