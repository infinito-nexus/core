from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from tests.utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")


def play_with_fake_container(
    base: Path,
    fake_container: Path,
    tasks: list[dict[str, Any]],
    extra: dict[str, Any],
) -> dict[str, Any]:
    """Args:
        base: a directory for this run alone. The stand-in finds it in
            ``STUB_ROOT`` and appends its calls to the file ``calls`` in it.
        fake_container: the script that stands in for the container command.
        tasks: the tasks of the play, which runs on this machine.
        extra: the extra variables of the play.

    Returns:
        ``rc``, the combined ``output`` on one line and the ``calls``, each
        as its list of words.
    """
    (base / "bin").mkdir()
    (base / "bin" / "container").symlink_to(fake_container)
    (base / "calls").write_text("", encoding="utf-8")
    play = {"hosts": "localhost", "connection": "local", "gather_facts": False}
    dump_yaml(base / "play.yml", [{**play, "tasks": tasks}])
    dump_yaml(
        base / "extra.yml", {"ansible_python_interpreter": sys.executable, **extra}
    )
    command = [str(PLAYBOOK), "-i", "localhost,", str(base / "play.yml")]
    result = subprocess.run(
        [*command, "-e", f"@{base / 'extra.yml'}"],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "PATH": f"{base / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "STUB_ROOT": str(base),
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(base / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    calls = read_text(str(base / "calls")).splitlines()
    return {
        "rc": result.returncode,
        "output": " ".join((result.stdout + result.stderr).split()),
        "calls": [call.split() for call in calls],
    }
