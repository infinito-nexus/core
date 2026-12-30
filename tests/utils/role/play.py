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
NODE_SHELL = PROJECT_ROOT / "tests" / "utils" / "fixtures" / "node_shell.sh"


def _swarm_inventory(base: Path, nodes: tuple[str, ...]) -> str:
    """Args:
        base: the directory of the run.
        nodes: the hosts of the group svc-swarm-node.

    Returns:
        The path of an inventory with these hosts, all of them this machine.
    """
    hosts = {}
    for node in nodes:
        shell = base / "bin" / node / "sh"
        shell.parent.mkdir()
        shell.symlink_to(NODE_SHELL)
        hosts[node] = {"ansible_shell_executable": str(shell)}
    inventory = base / "hosts.yml"
    dump_yaml(inventory, {"all": {"children": {"svc-swarm-node": {"hosts": hosts}}}})
    return str(inventory)


def play_with_fake_container(
    base: Path,
    fake_container: Path,
    tasks: list[dict[str, Any]],
    extra: dict[str, Any],
    inventory: dict[str, Any] | None = None,
    *,
    handlers: list[dict[str, Any]] | None = None,
    nodes: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Args:
        base: a directory for this run alone. The stand-in finds it in
            ``STUB_ROOT`` and appends its calls to the file ``calls`` in it.
        fake_container: the script that stands in for the container command.
        tasks: the tasks of the play, which runs on this machine.
        extra: the extra variables of the play.
        inventory: a YAML inventory for tasks that read groups or delegate to
            other hosts; localhost alone without it.
        handlers: the handlers of the play.
        nodes: the hosts of the group svc-swarm-node the play runs on, all of
            them this machine. The stand-in finds the host a call is meant for
            in ``STUB_NODE``. Without nodes the play runs on localhost.

    Returns:
        ``rc``, the combined ``output`` on one line and the ``calls``, each
        as its list of words.
    """
    (base / "bin").mkdir()
    (base / "bin" / "container").symlink_to(fake_container)
    (base / "calls").write_text("", encoding="utf-8")
    play = {
        "hosts": "svc-swarm-node" if nodes else "localhost",
        "connection": "local",
        "gather_facts": False,
        "handlers": handlers or [],
    }
    dump_yaml(base / "play.yml", [{**play, "tasks": tasks}])
    dump_yaml(
        base / "extra.yml", {"ansible_python_interpreter": sys.executable, **extra}
    )
    if nodes and inventory:
        raise ValueError("pass nodes or an inventory, not both")
    hosts = _swarm_inventory(base, nodes) if nodes else "localhost,"
    if inventory:
        hosts = str(base / "inventory.yml")
        dump_yaml(base / "inventory.yml", inventory)
    command = [str(PLAYBOOK), "-i", hosts, str(base / "play.yml")]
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
