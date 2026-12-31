"""Play plays on this host, and the tasks of one lab file against stand-ins."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

FIXTURES = Path(__file__).with_name("fixtures") / "lab"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
HERE = {
    "ansible_connection": "local",
    "ansible_python_interpreter": sys.executable,
}


def run(
    folder: Path,
    plays: Sequence[Mapping[str, Any]],
    groups: Mapping[str, Sequence[str]],
    environment: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """
    Args:
        folder: a scratch folder, which becomes the folder of the playbook.
        plays: the plays.
        groups: the hosts of each group; every one of them is this host.
        environment: what the plays see beside the environment of this program.

    Returns:
        The exit status and the output.
    """
    inventory, playbook = folder / "hosts.yml", folder / "play.yml"
    children = {
        name: {"hosts": {host: dict(HERE) for host in hosts}}
        for name, hosts in groups.items()
    }
    dump_yaml(inventory, {"all": {"children": children}})
    dump_yaml(playbook, list(plays))
    done = subprocess.run(
        [str(PLAYBOOK), "-i", str(inventory), str(playbook)],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(folder / "ansible-home"),
            "ANSIBLE_NOCOLOR": "1",
            **(environment or {}),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def play(
    tasks: str,
    programs: Mapping[str, str],
    answers: Mapping[str, str],
    proof: Mapping[str, str] | None = None,
    **variables: Any,
) -> tuple[int, str]:
    """
    Args:
        tasks: the file below ``playbooks/lab/tasks/kubernetes``.
        programs: the stand-in below ``fixtures/lab`` by the program it replaces.
        answers: the environment that tells the stand-ins what to answer.
        proof: what the tasks learn beside the role and its service. The
            stand-ins lie in ``playbook_dir``.
        variables: what the lab playbook sets beside the app under test.

    Returns:
        The exit status of the tasks and their output.
    """
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        for name, stand_in in programs.items():
            (folder / name).write_text(read_text(str(FIXTURES / stand_in)))
            (folder / name).chmod(0o755)
        path = PROJECT_ROOT / "playbooks/lab/tasks/kubernetes" / tasks
        content = {
            "hosts": "all",
            "gather_facts": False,
            "vars": {
                "proof": {"role": "web-app-x", "service": "app", **(proof or {})},
                **variables,
            },
            "tasks": [{"ansible.builtin.include_tasks": str(path)}],
        }
        environment = {
            "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
            "STAND_IN_STATE": str(folder),
            **answers,
        }
        return run(folder, [content], {"lab": ["localhost"]}, environment)
