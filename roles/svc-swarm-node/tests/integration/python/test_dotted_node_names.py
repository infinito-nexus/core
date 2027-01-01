"""Label and promote nodes whose names carry a domain, against a swarm that knows only the full names."""

import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles" / "svc-swarm-node" / "tasks"
STAND_IN = Path(__file__).with_name("fixtures") / "dotted_swarm.sh"
HOSTS = ("mgr-01", "mgr-02", "mgr-03")
VARIABLES = {
    "STACK_HOST": HOSTS[0],
    "SWARM_NODE_LABEL_HOST_ID": "host-id",
    "SWARM_NODE_LABEL_STACK_HOST": "stack-host",
    "swarm_node_labels": {},
}


def _full_name(host: str) -> str:
    return f"{host}.example.org"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestDottedNodeNames(unittest.TestCase):
    def _play(self, tasks_file: str) -> list[list[str]]:
        """Returns: the calls that changed the swarm."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        members = {"hosts": {host: {"ansible_connection": "local"} for host in HOSTS}}
        run = play_with_fake_container(
            base,
            STAND_IN,
            [
                {
                    "name": "Put the stand-in in the place of docker",
                    "ansible.builtin.file": {
                        "src": str(STAND_IN),
                        "dest": str(base / "bin" / "docker"),
                        "state": "link",
                    },
                },
                {
                    "name": "Name the machines",
                    "ansible.builtin.set_fact": {
                        "nodename": _full_name("{{ item }}"),
                        "hostname": "{{ item }}",
                        "cacheable": True,
                    },
                    "delegate_to": "{{ item }}",
                    "delegate_facts": True,
                    "loop": list(HOSTS),
                },
                {
                    "name": "Run the tasks of the role",
                    "ansible.builtin.include_tasks": str(TASKS / tasks_file),
                },
            ],
            VARIABLES,
            {
                "all": {
                    "children": {
                        "svc-swarm-node": members,
                        "svc-swarm-manager": members,
                    }
                }
            },
        )
        self.assertEqual(0, run["rc"], run["output"])
        return run["calls"]

    def test_every_node_gets_its_labels(self) -> None:
        calls = self._play("04_labels.yml")
        self.assertEqual([_full_name(host) for host in HOSTS], [c[-1] for c in calls])

    def test_every_listed_worker_becomes_a_manager(self) -> None:
        self.assertEqual(
            [["node", "promote", _full_name(host)] for host in HOSTS],
            self._play("05_managers.yml"),
        )


if __name__ == "__main__":
    unittest.main()
