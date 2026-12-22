from __future__ import annotations

import re
import unittest

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

FRONT = PROJECT_ROOT / "roles/svc-stack/tasks/batch/front.yml"
LATE = PROJECT_ROOT / "roles/svc-stack/tasks/batch/late.yml"
SERVE = PROJECT_ROOT / "roles/svc-stack/tasks/batch/serve.yml"
_ABSOLUTE = re.compile(r"path_absolute',\s*'([^']+)'")


def flattened(tasks: list[dict]) -> list[dict]:
    """
    Args:
        tasks: the parsed task list.
    """
    out: list[dict] = []
    for task in tasks or []:
        if "block" in task:
            out.extend(flattened(task["block"]))
            continue
        include = task.get("ansible.builtin.include_tasks") or task.get("include_tasks")
        target = _ABSOLUTE.search(str(include)) if include else None
        if target:
            out.append(task)
            out.extend(flattened(load_yaml_any(str(PROJECT_ROOT / target.group(1)))))
            continue
        out.append(task)
    return out


def access_render_index(tasks: list[dict]) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if str((task.get("stack_host_template") or {}).get("src", "")).endswith(
            "access.conf.j2"
        )
    )


def live_subnets_index(tasks: list[dict]) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if "docker_gwbridge" in str(task.get("ansible.builtin.shell") or "")
    )


def serve_index(tasks: list[dict]) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if task.get("ansible.builtin.include_tasks") in ("proxy.yml", "batch/serve.yml")
    )


def included(task: dict) -> object:
    return task.get("ansible.builtin.include_tasks") or task.get("include_tasks")


def delegation(task: dict) -> object:
    """
    Args:
        task: an include task.

    Returns:
        The host the include runs its tasks on, None for the play host.
    """
    include = included(task)
    apply = include.get("apply") if isinstance(include, dict) else None
    return (apply or {}).get("delegate_to") or task.get("delegate_to")


def including(tasks: list[dict], target: str) -> dict:
    return next(task for task in tasks if target in str(included(task) or ""))


class TestAccessRenderBatches(unittest.TestCase):
    def test_the_late_render_runs_where_the_front_batch_renders(self) -> None:
        batch = including(load_yaml_any(str(SERVE)), "batch/run.yml")
        late = including(load_yaml_any(str(LATE)), "access/conf.yml")
        self.assertIsNotNone(delegation(batch))
        self.assertEqual(delegation(late), delegation(batch))

    def test_the_delegation_check_catches_a_local_render(self) -> None:
        batch = including(load_yaml_any(str(SERVE)), "batch/run.yml")
        local = including(
            [{"ansible.builtin.include_tasks": "utils/access/conf.yml"}],
            "access/conf.yml",
        )
        self.assertNotEqual(delegation(local), delegation(batch))

    def test_the_front_batch_renders_access_before_its_vhosts(self) -> None:
        tasks = flattened(load_yaml_any(str(FRONT)))
        self.assertLess(live_subnets_index(tasks), access_render_index(tasks))
        self.assertLess(access_render_index(tasks), serve_index(tasks))

    def test_the_late_batch_renders_access_again(self) -> None:
        tasks = flattened(load_yaml_any(str(LATE)))
        self.assertLess(live_subnets_index(tasks), access_render_index(tasks))
        self.assertLess(access_render_index(tasks), serve_index(tasks))


if __name__ == "__main__":
    unittest.main()
