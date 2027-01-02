from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache.files import iter_project_files, read_text
from utils.cache.yaml import load_yaml_any

from .._policy_support import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    ROLE_DIR,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

TASKS_DIR = ROLE_DIR / "tasks"
STAGE_FILE = "08_playwright.yml"
STAGE_INCLUDER = "01_init.yml"
WRITER = "utils/playwright.yml"
TASK_INCLUDES = (
    "ansible.builtin.include_tasks",
    "include_tasks",
    "ansible.builtin.import_tasks",
    "import_tasks",
)
ROLE_INCLUDES = (
    "ansible.builtin.include_role",
    "include_role",
    "ansible.builtin.import_role",
    "import_role",
)
BLOCKS = ("block", "rescue", "always")


def _listed(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def include_key(task: dict) -> str | None:
    """
    Args:
        task: one task.

    Returns:
        The include or import module the task calls, None for any other task.
    """
    return next((key for key in (*TASK_INCLUDES, *ROLE_INCLUDES) if key in task), None)


def included_file(task: dict) -> str | None:
    """
    Args:
        task: one task.

    Returns:
        The task file it includes or imports as the task writes it, for a
        role include its ``tasks_from`` with ``.yml``; None for any other
        task and for a role include without ``tasks_from``.
    """
    key = include_key(task)
    if key is None:
        return None
    target = task[key]
    if key in ROLE_INCLUDES:
        if "tasks_from" not in target:
            return None
        name = target["tasks_from"]
        return name if name.endswith(".yml") else f"{name}.yml"
    return target["file"] if isinstance(target, dict) else target


def names_target(written: str, target: str) -> bool:
    """
    Args:
        written: an include target as a task writes it.
        target: a task file relative to the role's tasks directory.

    Returns:
        Whether ``written`` is ``target`` or a path ending in ``/<target>``,
        also inside a Jinja expression.
    """
    pattern = rf"(?:^|[/'\"\s]){re.escape(target)}(?=$|['\"\s])"
    return re.search(pattern, written) is not None


def _conditions(task: dict) -> list[str]:
    found = _listed(task["when"]) if "when" in task else []
    key = include_key(task)
    if key is not None and isinstance(task[key], dict):
        applied = task[key]
        if "apply" in applied and "when" in applied["apply"]:
            found = [*found, *_listed(applied["apply"]["when"])]
    return found


def _tasks(
    node: Any, inherited: tuple[str, ...]
) -> Iterator[tuple[dict, tuple[str, ...]]]:
    """
    Args:
        node: a parsed task file, task list or task.
        inherited: the conditions of the blocks around ``node``.

    Yields:
        ``(task, conditions)`` of every task, its conditions being its own
        ``when``, the ``when`` of an include's ``apply`` and those of the
        blocks around it.
    """
    if isinstance(node, list):
        for item in node:
            yield from _tasks(item, inherited)
    elif isinstance(node, dict):
        conditions = (*inherited, *_conditions(node))
        yield node, conditions
        for key in BLOCKS:
            if key in node:
                yield from _tasks(node[key], conditions)


def role_task_files() -> dict[str, str]:
    """
    Returns:
        ``{path relative to the role's tasks directory: text}`` of every task
        file of the role.
    """
    return {
        str(Path(path).relative_to(TASKS_DIR)): read_text(path)
        for path in iter_project_files(extensions=(".yml",))
        if path.startswith(f"{TASKS_DIR}{os.sep}")
    }


def role_stages() -> dict[str, Any]:
    """
    Returns:
        ``{path relative to the role's tasks directory: parsed tasks}`` of
        every task file of the role.
    """
    return {path: load_yaml_any(str(TASKS_DIR / path)) for path in role_task_files()}


def includers(stages: dict[str, Any], target: str) -> dict[str, list[tuple[str, ...]]]:
    """
    Args:
        stages: see ``role_stages``.
        target: a task file relative to the role's tasks directory.

    Returns:
        ``{path: [conditions of each include]}`` of every task file that
        includes ``target``.
    """
    found: dict[str, list[tuple[str, ...]]] = {}
    for path, tasks in stages.items():
        for task, conditions in _tasks(tasks, ()):
            written = included_file(task)
            if written is not None and names_target(written, target):
                found.setdefault(path, []).append(conditions)
    return found


def wiring_findings(stages: dict[str, Any]) -> list[str]:
    """
    Args:
        stages: see ``role_stages``.

    Returns:
        One message per task file beside ``08_playwright.yml`` that includes
        the writer, one when ``08_playwright.yml`` has another includer than
        ``01_init.yml``, and one per include of it that carries a condition.
    """
    findings = [
        f"{path} includes {WRITER}"
        for path in includers(stages, WRITER)
        if path != STAGE_FILE
    ]
    stage = includers(stages, STAGE_FILE)
    if sorted(stage) != [STAGE_INCLUDER]:
        findings.append(f"{STAGE_FILE} is included by {sorted(stage)}")
    findings.extend(
        f"{path} includes {STAGE_FILE} under {' and '.join(conditions)}"
        for path, includes in stage.items()
        for conditions in includes
        if conditions
    )
    return findings
