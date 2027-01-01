from __future__ import annotations

import shlex
import subprocess
from typing import TYPE_CHECKING, Any

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

from ._mirrors import direct_env

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

SHARED = "tasks/utils/fetch.yml"


def trusted(value: Any) -> Any:
    """
    Args:
        value: a parsed YAML value.

    Returns:
        The value with every string marked as a template.
    """
    if isinstance(value, dict):
        return {key: trusted(entry) for key, entry in value.items()}
    if isinstance(value, list):
        return [trusted(entry) for entry in value]
    return trust_as_template(value) if isinstance(value, str) else value


def downloads(tasks: Path) -> list[dict[str, Any]]:
    """
    Args:
        tasks: a task file of a role.

    Returns:
        What each of its downloads hands to the shared tasks.
    """
    return [
        task["vars"]
        for task in load_yaml_any(str(tasks))
        if SHARED in str(task.get("ansible.builtin.include_tasks", ""))
    ]


def run(
    download: Mapping[str, Any], variables: Mapping[str, Any]
) -> subprocess.CompletedProcess[str]:
    """
    Args:
        download: one entry of :func:`downloads`.
        variables: what the role knows, its own variables as templates.

    Returns:
        The program of the shared tasks, started with what they hand to it.
    """
    known = Templar(
        loader=DataLoader(),
        variables={
            **variables,
            **trusted(download),
            "playbook_dir": str(PROJECT_ROOT),
        },
    )
    task = next(
        task
        for task in load_yaml_any(str(PROJECT_ROOT / SHARED))
        if "ansible.builtin.script" in task
    )
    script = known.template(trusted(task["ansible.builtin.script"]))
    given = known.template(trusted(task["environment"]))
    return subprocess.run(
        [script["executable"], *shlex.split(script["cmd"])],
        env=direct_env(**{name: str(value) for name, value in given.items()}),
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
