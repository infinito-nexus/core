from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

_wrapper = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_wrapper}._pods")
_installed = importlib.import_module(f"{_wrapper}._installed")

CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
INSTALLING = threading.Lock()
READY, STARTING, ABSENT, SILENT = "ready", "starting", "absent", "silent"


class Outcome(NamedTuple):
    """
    Args:
        code: the exit status of the play.
        log: what the play printed.
        calls: what the tasks asked of the container engine, in a cluster of
            ``kubectl`` without its queries.
    """

    code: int
    log: str
    calls: list[str]


def _workload(role: str, service: str, state: str) -> str | None:
    """
    Args:
        role: the namespace.
        service: the name of the workload.
        state: as in ``outcome``.

    Returns:
        What ``kubectl get`` prints for it, None where the cluster is silent.
    """
    if state == SILENT:
        return None
    if state == ABSENT:
        return ""
    known = _pods.deployment(availableReplicas=int(state == READY))
    named = known["metadata"] | {"name": service, "namespace": role}
    return json.dumps(known | {"metadata": named})


def _programs(
    folder: Path,
    mode: str,
    workload: str | None,
    runs: bool,
) -> dict[str, str]:
    """
    Args:
        folder: takes the programs the tasks find first.
        mode: the deployment mode.
        workload: what the cluster prints when it is asked for the service,
            None where it does not answer.
        runs: whether a command in a pod runs here.

    Returns:
        The variables these programs read.
    """
    folder.mkdir()
    if mode != KUBERNETES:
        (folder / "container").symlink_to(CONTAINER)
        return {}
    with INSTALLING:
        _installed.install(folder)
    (folder / "kubectl").write_text(_pods.KUBECTL)
    (folder / "kubectl").chmod(0o755)
    answers = {
        "KUBECTL_ANSWER": workload,
        "KUBECTL_PODS": json.dumps({"items": [_pods.pod("app-a")]}),
        "KUBECTL_JOBS": json.dumps({"items": []}),
    }
    for name, answer in answers.items():
        if answer is not None:
            (folder / name).write_text(answer)
    through = {} if runs else {"KUBECTL_THROUGH": str(shutil.which("true"))}
    return {
        **through,
        **{name: str(folder / name) for name in answers},
    }


def outcome(
    role: str,
    service: str,
    tasks: Sequence[Mapping[str, Any]],
    mode: str,
    variables: Mapping[str, Any],
    *,
    state: str = READY,
    runs: bool = False,
) -> Outcome:
    """
    Args:
        role: the role whose variables the tasks use.
        service: the service that runs in the cluster.
        tasks: what to run.
        mode: the deployment mode.
        variables: what a deploy would have set before.
        state: what the cluster holds of the service: ``READY``, ``STARTING``
            when its pod answers no health check, ``ABSENT`` before the first
            deploy, ``SILENT`` when the cluster itself does not answer.
        runs: whether a command in a pod runs here; it succeeds and prints
            nothing otherwise, as every command in a container of the engine does.

    Returns:
        What came of the play.
    """
    home = PROJECT_ROOT / "roles" / role
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        for name in ("group_vars", "roles", "tasks", "templates", "utils"):
            (root / name).symlink_to(PROJECT_ROOT / name)
        (root / "files").symlink_to(home / "files")
        calls, play = root / "calls", root / "play.yml"
        steps = {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "vars_files": [str(home / ROLE_FILE_VARS_MAIN)],
            "tasks": list(tasks),
        }
        play.write_text(json.dumps([steps]))
        given = {
            "DEPLOYMENT_MODE": mode,
            "IS_COMPOSE_MODE": mode == COMPOSE,
            "IS_SWARM_MODE": mode == SWARM,
            "IS_KUBERNETES_MODE": mode == KUBERNETES,
            "IS_CLUSTER_MODE": mode != COMPOSE,
            "IS_STACK_HOST": True,
            "STACK_HOST": "localhost",
            "MASK_CREDENTIALS_IN_LOGS": False,
            "ansible_become": False,
            "ansible_python_interpreter": sys.executable,
            **variables,
        }
        programs = root / "bin"
        done = subprocess.run(
            [str(PLAYBOOK), "-i", "localhost,", str(play), "-e", json.dumps(given)],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                **_programs(programs, mode, _workload(role, service, state), runs),
                "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
                "CALLS": str(calls),
                "KUBECTL_LOG": str(calls),
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(root / "ansible-home"),
                "ANSIBLE_LOCAL_TEMP": str(root / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        asked = read_text(str(calls)).splitlines() if calls.is_file() else []
        return Outcome(
            done.returncode,
            done.stdout + done.stderr,
            [call for call in asked if not call.startswith("get ")],
        )
