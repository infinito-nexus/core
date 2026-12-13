from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CORE = load_yaml_any(
    str(PROJECT_ROOT / "roles" / "svc-net-tor" / "tasks" / "00_core.yml"),
    default_if_missing=[],
)


def _task(predicate) -> tuple[int, dict]:
    (found,) = [(index, task) for index, task in enumerate(CORE) if predicate(task)]
    return found


def _cleanup() -> tuple[int, dict]:
    return _task(
        lambda task: (
            (task.get("ansible.builtin.file") or {}).get("path")
            == "{{ TOR_LEGACY_DIR }}"
        )
    )


class TestLegacyCleanup(unittest.TestCase):
    def test_it_runs_after_the_keys_and_the_new_stack_are_in_place(self) -> None:
        index, _ = _task(
            lambda task: (
                (task.get("ansible.builtin.file") or {}).get("path")
                == "{{ TOR_LEGACY_DIR }}"
            )
        )
        keys, _ = _task(lambda task: task.get("register") == "_tor_hs_keys")
        stack, _ = _task(
            lambda task: (
                (task.get("include_role") or {}).get("name") == "sys-svc-compose"
            )
        )
        restart, _ = _task(lambda task: task.get("register") == "_tor_node_restart")
        self.assertGreater(index, max(keys, stack, restart))

    def test_the_checks_run_on_the_same_nodes_before_the_removal(self) -> None:
        index, _ = _cleanup()
        resolve_at, _ = _task(
            lambda task: task.get("register") == "_tor_legacy_resolved"
        )
        stat_at, _ = _task(lambda task: task.get("register") == "_tor_legacy_stat")
        self.assertLess(max(resolve_at, stat_at), index)


if __name__ == "__main__":
    unittest.main()
