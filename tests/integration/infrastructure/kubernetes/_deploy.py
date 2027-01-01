"""Run the steps that deploy an engine against a cluster in one file."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

CLUSTER = Path(__file__).parent / "fixtures/deploy/_cluster.py"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
HERE = {"ansible_connection": "local", "ansible_python_interpreter": sys.executable}
FILES = ("ansible.builtin.file", "stack_host_template")
SHARED = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/kubernetes/engine"
END = "end.yml"
CLUSTER_ONLY = (END, "held.yml")


@dataclass(frozen=True)
class Done:
    """
    Attributes:
        code: how the deploy ended.
        said: what it printed.
        calls: what it changed, in this order.
        held: what runs in the cluster afterwards.
    """

    code: int
    said: str
    calls: list[str]
    held: list[dict[str, Any]]


def pod_on(place: str, name: str, marks: Mapping[str, str]) -> dict[str, Any]:
    """
    Args:
        place: the server it runs on.
        name: the name of the pod.
        marks: its labels.

    Returns:
        A pod as the cluster lists it.
    """
    return {
        "kind": "Pod",
        "metadata": {"name": name, "labels": dict(marks)},
        "spec": {"nodeName": place},
    }


def _included(task: Mapping[str, Any]) -> str:
    include = task.get("include_tasks") or ""
    return str(include["file"] if isinstance(include, dict) else include)


def _is_elsewhere(task: Mapping[str, Any], left_out: Sequence[str]) -> bool:
    """
    Args:
        task: a step of the role.
        left_out: the task files of the role that need more than a cluster.

    Returns:
        Whether the step builds an image, writes a file of the host or belongs
        to the shared steps that need more than a cluster.
    """
    include = _included(task)
    return (
        "path_absolute" in include
        or include.startswith("utils/")
        or include in left_out
        or any(module in task for module in FILES)
    )


def _steps(tasks: list[dict[str, Any]], left_out: Sequence[str]) -> list[dict]:
    found = []
    for task in tasks:
        shared = [name for name in CLUSTER_ONLY if f"/engine/{name}" in _included(task)]
        if shared:
            found.append({**task, "include_tasks": shared[0]})
            continue
        if _is_elsewhere(task, left_out):
            continue
        if "block" in task:
            found.append({**task, "block": _steps(task["block"], left_out)})
        elif "kubernetes_engine" in task:
            call = {"argv": ["apply"], "stdin": task["kubernetes_engine"]["manifests"]}
            rest = {k: item for k, item in task.items() if k != "kubernetes_engine"}
            found.append({**rest, "ansible.builtin.command": call})
        else:
            found.append(task)
    return found


def deploy(
    role: str,
    first: str,
    variables: Mapping[str, Any],
    held: list[dict[str, Any]],
    answers: Mapping[str, list[str]],
    left_out: Sequence[str] = (),
    restored: Sequence[str] = (),
    later: Sequence[Mapping[str, Any]] = (),
) -> Done:
    """
    Args:
        role: the role of the engine.
        first: its task file for Kubernetes.
        variables: what the steps read.
        held: the objects the cluster lists before.
        answers: the directories each instance holds, for an engine that has any.
        left_out: the task files of the role that need more than a cluster.
        restored: the directory before and after a restore that comes once the
            deploy has looked at the cluster.
        later: the servers, when they are read once more before all instances end.

    Returns:
        How it ended.
    """
    source = PROJECT_ROOT / "roles" / role
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        for program in ("kubectl", "apply"):
            shutil.copy(CLUSTER, folder / program)
            (folder / program).chmod(0o755)
        state = {"held": held, "answers": dict(answers), "restored": restored}
        (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
        (folder / "templates").symlink_to(source / "templates")
        own = sorted((source / "tasks").glob("*.yml"))
        for path in (*own, *(SHARED / name for name in CLUSTER_ONLY)):
            tasks = load_yaml_any(str(path)) or []
            steps = _steps(tasks, left_out)
            if later and path.name == END:
                steps.insert(0, {"ansible.builtin.set_fact": {"engine_servers": later}})
            dump_yaml(folder / path.name, steps)
        dump_yaml(folder / "hosts.yml", {"all": {"hosts": {"one": HERE}}})
        play = {
            "hosts": "one",
            "gather_facts": False,
            "vars": {"STACK_HOST": "one", "application_id": role, **variables},
            "tasks": [{"include_tasks": first}],
        }
        dump_yaml(folder / "play.yml", [play])
        call = [
            str(PLAYBOOK),
            "-i",
            str(folder / "hosts.yml"),
            str(folder / "play.yml"),
        ]
        done = subprocess.run(
            call,
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_FILTER_PLUGINS": str(source / "filter_plugins"),
                "ANSIBLE_HOME": str(folder / "home"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = folder / "calls"
        lines = []
        if calls.exists():
            lines = calls.read_text().splitlines()  # nocheck: cache-read  it changes
        state = folder / "state.json"
        after = json.loads(state.read_text())  # nocheck: cache-read  it changes
    said = done.stdout + done.stderr
    return Done(done.returncode, said, lines, after["held"])
