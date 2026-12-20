from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any


def _conditions(task) -> list[str]:
    when = task.get("when") or []
    return [when] if isinstance(when, str) else list(when)


def _flatten(tasks, inherited=()):
    for task in tasks or []:
        conditions = (*inherited, *_conditions(task))
        yield task, conditions
        yield from _flatten(task.get("block"), conditions)


def _gated_on_consumers(conditions) -> bool:
    return any("LITELLM_CONSUMER_KEYS" in condition for condition in conditions)


def _revocation_runs_without_consumers(core_tasks, key_tasks) -> bool:
    include = next(
        conditions
        for task, conditions in _flatten(core_tasks)
        if task.get("ansible.builtin.include_tasks") == "01_keys.yml"
    )
    ensure = next(
        conditions
        for task, conditions in _flatten(key_tasks)
        if "ensure_keys.py" in str(task.get("ansible.builtin.shell", ""))
    )
    return not _gated_on_consumers(include) and not _gated_on_consumers(ensure)


class TestRevocationRunsWheneverTheGatewayRuns(unittest.TestCase):
    ROLE = PROJECT_ROOT / "roles/svc-ai-litellm/tasks"

    def test_a_gateway_without_local_consumers_still_revokes(self):
        self.assertTrue(
            _revocation_runs_without_consumers(
                load_yaml_any(self.ROLE / "00_core.yml"),
                load_yaml_any(self.ROLE / "01_keys.yml"),
            )
        )

    def test_the_check_refuses_the_key_step_gated_on_local_consumers(self):  # nocheck: test.text-presence -- negative control: runs the parsed-task gate checker on planted task lists  # fmt: skip
        key_tasks = load_yaml_any(self.ROLE / "01_keys.yml")
        include = {"ansible.builtin.include_tasks": "01_keys.yml"}
        gated_task = [{**include, "when": "LITELLM_CONSUMER_KEYS | length > 0"}]
        gated_block = [
            {"when": ["LITELLM_CONSUMER_KEYS | length > 0"], "block": [include]}
        ]
        for core_tasks in (gated_task, gated_block):
            with self.subTest(core_tasks=core_tasks):
                self.assertFalse(
                    _revocation_runs_without_consumers(core_tasks, key_tasks)
                )

    def test_the_steps_that_need_a_consumer_key_stay_gated(self):
        conditions = next(
            conditions
            for task, conditions in _flatten(load_yaml_any(self.ROLE / "01_keys.yml"))
            if task.get("ansible.builtin.include_tasks") == "utils/prove_keys.yml"
        )
        self.assertTrue(_gated_on_consumers(conditions))


if __name__ == "__main__":
    unittest.main()
