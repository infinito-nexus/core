from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

TASKS = Path("roles/sys-svc-mail-smtp/tasks")
NODES = ("manager", "worker-a", "worker-b")
STUB = [{"name": "Stop the mail relay", "ansible.builtin.command": "true"}]


def _touched_hosts(groups: dict[str, dict]) -> list[str]:
    """Run the task file on the first node with a harmless ``disable.yml``.

    Args:
        groups: the inventory groups the play sees.

    Returns:
        The hosts the stubbed task ran on, in order.

    Raises:
        RuntimeError: when ansible-playbook exits non-zero.
    """
    with tempfile.TemporaryDirectory(prefix="smtp-disable-nodes-") as tmp:
        work = Path(tmp)
        (work / TASKS).mkdir(parents=True)
        shutil.copy(PROJECT_ROOT / TASKS / "disable_nodes.yml", work / TASKS)
        dump_yaml(work / TASKS / "disable.yml", STUB)
        dump_yaml(
            work / "inventory.yml",
            {
                "all": {
                    "hosts": dict.fromkeys(NODES),
                    "vars": {
                        "ansible_connection": "local",
                        "ansible_python_interpreter": sys.executable,
                    },
                    "children": groups,
                }
            },
        )
        dump_yaml(
            work / "play.yml",
            [
                {
                    "hosts": NODES[0],
                    "gather_facts": False,
                    "tasks": [{"include_tasks": str(TASKS / "disable_nodes.yml")}],
                }
            ],
        )
        result = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(work / "inventory.yml"),
                str(work / "play.yml"),
            ],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(work / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(work / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise RuntimeError(
            f"ansible-playbook failed\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    delegated = re.findall(
        rf"^changed: \[{NODES[0]}(?: -> ([\w-]+))?", result.stdout, re.MULTILINE
    )
    return [host or NODES[0] for host in delegated]


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestDisableNodes(unittest.TestCase):
    def test_a_swarm_frees_the_ports_on_every_node(self) -> None:
        members = {"svc-swarm-node": {"hosts": dict.fromkeys(NODES)}}
        self.assertEqual(_touched_hosts(members), list(NODES))

    def test_a_single_host_frees_its_own_ports(self) -> None:
        self.assertEqual(_touched_hosts({}), [NODES[0]])


if __name__ == "__main__":
    unittest.main()
