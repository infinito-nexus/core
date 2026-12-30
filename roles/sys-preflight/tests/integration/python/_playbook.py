from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")


def plant_command(base: Path, name: str, source: str) -> None:
    """Put a Python script in the place of a command.

    Args:
        base: directory of the run, whose ``bin`` leads the PATH.
        name: command to stand in for.
        source: its Python source, ``{python}`` stands for the interpreter.
    """
    command = base / "bin" / name
    command.parent.mkdir(exist_ok=True)
    command.write_text(source.replace("{python}", sys.executable), encoding="utf-8")
    command.chmod(0o755)


def run_tasks(
    base: Path, tasks_from: str, extra: dict[str, Any]
) -> subprocess.CompletedProcess[str]:
    """Args:
        base: directory of the run.
        tasks_from: task file of sys-preflight that runs.
        extra: the variables it reads.

    Returns:
        The finished playbook run on localhost.
    """
    (base / "roles").symlink_to(PROJECT_ROOT / "roles")
    role = {"name": "sys-preflight", "tasks_from": tasks_from}
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "tasks": [{"ansible.builtin.include_role": role}],
    }
    dump_yaml(base / "play.yml", [play])
    variables = {
        **extra,
        "ansible_become": False,
        "ansible_python_interpreter": sys.executable,
    }
    env = {
        **os.environ,
        "PATH": f"{base / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
        "ANSIBLE_HOME": str(base / "ansible-home"),
        "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
        "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
    }
    return subprocess.run(
        [
            str(PLAYBOOK),
            "-i",
            "localhost,",
            str(base / "play.yml"),
            "-e",
            json.dumps(variables),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
