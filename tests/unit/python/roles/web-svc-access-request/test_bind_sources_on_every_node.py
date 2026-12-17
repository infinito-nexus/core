# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_str

ROLE = PROJECT_ROOT / "roles/web-svc-access-request"
TASKS = ROLE / "tasks"
STAGE = TASKS / "utils/stack/stage.yml"
CORE = TASKS / "00_core.yml"
RENDERER = "roles/sys-svc-compose/tasks/utils/render_replicated_templates.yml"
STACK_HOST_ONLY = ("stack_host_template", "stack_host_copy")
CONFIG_HOST = "ACCESS_REQUEST_CONFIG_HOST"
CHANGED = "access_request_config_changed"
INCLUDES = ("ansible.builtin.include_tasks", "include_tasks")

Scoped = tuple[dict, list[dict]]


def _scoped(path: Path) -> list[Scoped]:
    """Args:
        path: the task file; a missing one has no tasks.

    Returns:
        Every task of the file, blocks flattened in, each with the blocks
        that enclose it, outermost first.
    """
    if not path.is_file():
        return []
    out: list[Scoped] = []
    queue: list[Scoped] = [
        (task, []) for task in load_yaml_str(read_text(str(path))) or []
    ]
    while queue:
        task, parents = queue.pop(0)
        if not isinstance(task, dict):
            continue
        out.append((task, parents))
        for nested in ("block", "rescue", "always"):
            queue.extend((child, [*parents, task]) for child in task.get(nested) or [])
    return out


def _tasks(path: Path) -> list[dict]:
    return [task for task, _ in _scoped(path)]


def _spec(task: dict, keys: tuple[str, ...]) -> dict:
    for key in keys:
        value = task.get(key)
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            return {"file": value}
    return {}


def _whens(task: dict, parents: list[dict]) -> list[str]:
    """Args:
        task: one task.
        parents: the blocks enclosing it.

    Returns:
        Every condition the task runs under, its own and inherited ones.
    """
    out: list[str] = []
    for step in [*parents, task]:
        when = step.get("when")
        if isinstance(when, list):
            out.extend(str(item) for item in when)
        elif when is not None:
            out.append(str(when))
    return out


def _stage_config_entries() -> list[dict]:
    return [
        entry
        for task in _tasks(STAGE)
        if RENDERER in _spec(task, INCLUDES).get("file", "")
        for entry in (task.get("vars") or {}).get("role_templates") or []
        if CONFIG_HOST in str(entry["dest"])
    ]


def _role_task_files() -> list[Path]:
    prefix = str(TASKS) + "/"
    return [
        Path(path)
        for path in iter_project_files(extensions=(".yml",))
        if path.startswith(prefix)
    ]


class TestBindSourcesOnEveryNode(unittest.TestCase):
    def test_the_stage_replicates_config_json_without_a_compose_notify(self) -> None:
        self.assertEqual(
            [(entry["src"], entry.get("notify")) for entry in _stage_config_entries()],
            [("config.json.j2", [])],
            "swarm schedules access-request on any node, so config.json must "
            "exist on all of them before the backend deploys the stack; the "
            "stage runs before compose.yml exists, so it notifies nothing",
        )

    def test_no_task_renders_config_json_on_the_stack_host_only(self) -> None:
        files = _role_task_files()
        self.assertTrue({CORE, STAGE} <= set(files), files)
        offenders = [
            f"{path}: {module}"
            for path in files
            for task in _tasks(path)
            for module in STACK_HOST_ONLY
            if CONFIG_HOST in str((task.get(module) or {}).get("dest"))
        ]
        self.assertEqual(offenders, [])

    def test_core_relays_a_staged_change_and_tolerates_a_stageless_run(
        self,
    ) -> None:
        staged = [
            task
            for task in _tasks(STAGE)
            if CHANGED in (task.get("ansible.builtin.set_fact") or {})
        ]
        self.assertEqual(len(staged), 1)
        relays = [
            task
            for task in _tasks(CORE)
            if "compose-up" in (task.get("notify") or [])
            and _whens(task, [])[:2] == [f"{CHANGED} is defined", f"{CHANGED} | bool"]
        ]
        self.assertEqual(len(relays), 1)
        self.assertEqual(
            [task for task in _tasks(CORE) if "ansible.builtin.assert" in task],
            [],
            "a sync_scope=task run enters 00_core without the stage",
        )


if __name__ == "__main__":
    unittest.main()
