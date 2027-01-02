from __future__ import annotations

from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

ROLE = PROJECT_ROOT / "roles/svc-net-matterbridge"
TASKS = ROLE / "tasks"


def render(text: str, variables: dict) -> object:
    """Return the value Ansible computes for ``text``.

    Args:
        text: a template.
        variables: the variables it reads.
    """
    return Templar(loader=DataLoader(), variables=variables).template(
        _trust_as_template(text)
    )


def flat(tasks: list[dict]) -> list[dict]:
    """Return the tasks with every block replaced by its own tasks.

    Args:
        tasks: a list of tasks.
    """
    return [
        {**({"when": task["when"]} if "when" in task else {}), **inner}
        for task in tasks
        for inner in (flat(task["block"]) if "block" in task else [task])
    ]


def holds(task: dict, facts: dict) -> bool:
    """Return whether the condition of the task lets it run.

    Args:
        task: a task.
        facts: the variables the condition reads.
    """
    conditions = task.get("when", [])
    if isinstance(conditions, str):
        conditions = [conditions]
    return all(render("{{ " + one + " }}", facts) for one in conditions)


def reached(task_file: str, facts: dict) -> list[str]:
    """Return the task files of the role a deploy runs, in their order.

    Args:
        task_file: path of the first task file below ``tasks/``.
        facts: the variables the conditions and the paths read.
    """
    files = [task_file]
    includes = [
        task
        for task in flat(load_yaml_any(str(TASKS / task_file)))
        if "ansible.builtin.include_tasks" in task
        and "lookup(" not in task["ansible.builtin.include_tasks"]
    ]
    for task in includes:
        if not holds(task, facts):
            continue
        known = {**facts, **task.get("vars", {})}
        path = str(render(task["ansible.builtin.include_tasks"], known))
        included = Path(task_file).parent / path
        files += reached(str(included), known)
    return files


def runs(task: dict, facts: dict) -> list[dict]:
    """Return the variables of every run of the task, none when its condition fails.

    Args:
        task: a task.
        facts: the variables the play knows.
    """
    if not holds(task, facts):
        return []
    own = {key: render(value, facts) for key, value in task.get("vars", {}).items()}
    if "loop" not in task:
        return [{**facts, **own}]
    name = task["loop_control"]["loop_var"]
    return [{**facts, **own, name: item} for item in render(task["loop"], facts)]


def first_refusal(task_file: str, facts: dict) -> str:
    """Return the message of the first assert that stops the deploy, or an empty string.

    Args:
        task_file: path of the task file below ``tasks/``.
        facts: the variables its asserts read.
    """
    asserts = [
        task
        for task in flat(load_yaml_any(str(TASKS / task_file)))
        if "ansible.builtin.assert" in task
    ]
    for task in asserts:
        check = task["ansible.builtin.assert"]
        for variables in runs(task, facts):
            if not all(render("{{ " + c + " }}", variables) for c in check["that"]):
                return str(render(check["fail_msg"], variables))
    return ""
