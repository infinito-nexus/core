"""The test interval of the RBAC sync runs wherever a hook's container can run.

The shipped tasks that start and stop it run in real Ansible over the servers
of a swarm; a stand-in notes the server each command reaches.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import ROLE

NOTE = Path(__file__).parent / "fixtures" / "note_node.sh"
PREFIX = "TEST_E2E_PLAYWRIGHT_RBAC_SYNC_"
SERVERS = ("mgr-01", "mgr-02", "wrk-01", "wrk-02")
TASK_FILES = ("tasks/03_run_pass.yml", "tasks/01_setup/parallel.yml")


def _interval_tasks(node: object) -> list[dict]:
    """Args:
        node: a parsed task file or a part of it.

    Returns:
        The tasks below it that run the start or the stop command.
    """
    if isinstance(node, list):
        return [task for part in node for task in _interval_tasks(part)]
    if not isinstance(node, dict):
        return []
    argv = (node.get("ansible.builtin.command") or {}).get("argv")
    if isinstance(argv, str) and PREFIX in argv:
        return [node]
    return [task for part in node.values() for task in _interval_tasks(part)]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRbacSyncNodes(unittest.TestCase):
    def reached(
        self, task_file: str, directory: tuple[str, ...]
    ) -> dict[str, set[str]]:
        """Args:
            task_file: the task file of the role.
            directory: the servers of the group svc-db-openldap.

        Returns:
            The servers the start and the stop reached.
        """
        tasks = [
            {
                "ansible.builtin.add_host": {
                    "name": "{{ item }}",
                    "groups": "svc-db-openldap",
                },
                "loop": list(directory),
            }
        ]
        shipped = _interval_tasks(load_yaml_any(str(ROLE / task_file)))
        tasks.append(
            {"when": "inventory_hostname == STACK_HOST", "block": shipped},
        )
        with tempfile.TemporaryDirectory() as tmp:
            run = play_with_fake_container(
                Path(tmp),
                NOTE,
                tasks,
                {
                    "ansible_become": False,
                    "STACK_HOST": SERVERS[0],
                    f"{PREFIX}NODES": load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[
                        f"{PREFIX}NODES"
                    ],
                    f"{PREFIX}START": ["container", "start"],
                    f"{PREFIX}STOP": ["container", "stop"],
                    "_playwright_rbac_hook": {"stat": {"exists": True}},
                    "_playwright_rbac_hooked": True,
                },
                nodes=SERVERS,
            )
        self.assertEqual(run["rc"], 0, run["output"][-3000:])
        return {
            verb: {server for called, server in run["calls"] if called == verb}
            for verb in ("start", "stop")
        }

    def test_it_runs_on_every_server_that_holds_the_directory(self) -> None:
        for task_file in TASK_FILES:
            with self.subTest(file=task_file):
                reached = self.reached(task_file, SERVERS[:3])
                self.assertEqual(reached["start"], set(SERVERS[:3]))
                self.assertEqual(reached["stop"], reached["start"])

    def test_one_directory_server_runs_it_alone(self) -> None:
        reached = self.reached(TASK_FILES[0], SERVERS[:1])
        self.assertEqual(reached["start"], {SERVERS[0]})

    def test_without_a_directory_the_stack_host_still_runs_it(self) -> None:
        reached = self.reached(TASK_FILES[0], ())
        self.assertEqual(reached["start"], {SERVERS[0]})


if __name__ == "__main__":
    unittest.main()
