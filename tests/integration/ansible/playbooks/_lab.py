"""Play the tasks of one lab file on this host, against stand-ins."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping

FIXTURES = Path(__file__).with_name("fixtures") / "lab"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")


def play(
    tasks: str,
    programs: Mapping[str, str],
    answers: Mapping[str, str],
    **proof: str,
) -> tuple[int, str]:
    """
    Args:
        tasks: the file below ``playbooks/lab/tasks/kubernetes``.
        programs: the stand-in below ``fixtures/lab`` by the program it replaces.
        answers: the environment that tells the stand-ins what to answer.
        proof: what the tasks learn beside the role and its service. The
            stand-ins lie in ``playbook_dir``.

    Returns:
        The exit status of the tasks and their output.
    """
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for name, stand_in in programs.items():
            (root / name).write_text(read_text(str(FIXTURES / stand_in)))
            (root / name).chmod(0o755)
        path = PROJECT_ROOT / "playbooks/lab/tasks/kubernetes" / tasks
        content = {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "environment": {
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "STAND_IN_STATE": str(root),
                **answers,
            },
            "vars": {
                "ansible_python_interpreter": sys.executable,
                "proof": {"role": "web-app-x", "service": "app", **proof},
            },
            "tasks": [{"ansible.builtin.include_tasks": str(path)}],
        }
        dump_yaml(root / "play.yml", [content])
        done = subprocess.run(
            [str(PLAYBOOK), "-i", "localhost,", str(root / "play.yml")],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(root / "ansible-home"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
    return done.returncode, done.stdout + done.stderr
